package scheduler

import (
	"errors"
	"testing"
	"time"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
)

func TestCronValidationAndNextRun(t *testing.T) {
	base := time.Date(2026, 12, 30, 10, 0, 0, 0, time.UTC)
	next, err := NextCronRun("*/15 * * * *", base)
	if err != nil {
		t.Fatalf("expected valid cron expression, got error: %v", err)
	}
	want := time.Date(2026, 12, 30, 10, 15, 0, 0, time.UTC)
	if !next.Equal(want) {
		t.Fatalf("expected next run %v, got %v", want, next)
	}

	if _, err := ValidateCron("invalid cron"); err == nil {
		t.Fatal("expected invalid cron expression to fail")
	}
}

func TestDAGTopologicalSortAndCycleDetection(t *testing.T) {
	validSpec := model.DAGSpec{
		Nodes: []model.DAGNode{
			{ID: "load", DependsOn: []string{"transform"}, ExecutorType: model.ExecutorTypeNoop},
			{ID: "extract", ExecutorType: model.ExecutorTypeNoop},
			{ID: "transform", DependsOn: []string{"extract"}, ExecutorType: model.ExecutorTypeNoop},
		},
	}
	ordered, err := ValidateAndSortDAG(validSpec)
	if err != nil {
		t.Fatalf("expected valid DAG, got error: %v", err)
	}
	if len(ordered) != 3 || ordered[0].ID != "extract" || ordered[1].ID != "transform" || ordered[2].ID != "load" {
		t.Fatalf("unexpected topological order: %+v", ordered)
	}

	cycleSpec := model.DAGSpec{
		Nodes: []model.DAGNode{
			{ID: "a", DependsOn: []string{"b"}, ExecutorType: model.ExecutorTypeNoop},
			{ID: "b", DependsOn: []string{"a"}, ExecutorType: model.ExecutorTypeNoop},
		},
	}
	if _, err := ValidateAndSortDAG(cycleSpec); !errors.Is(err, ErrDAGCycle) {
		t.Fatalf("expected ErrDAGCycle, got: %v", err)
	}

	missingDepSpec := model.DAGSpec{
		Nodes: []model.DAGNode{
			{ID: "a", DependsOn: []string{"ghost"}, ExecutorType: model.ExecutorTypeNoop},
		},
	}
	if _, err := ValidateAndSortDAG(missingDepSpec); !errors.Is(err, ErrDAGInvalidDep) {
		t.Fatalf("expected ErrDAGInvalidDep, got: %v", err)
	}
}
