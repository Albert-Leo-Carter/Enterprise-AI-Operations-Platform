package scheduler

import (
	"errors"
	"fmt"
	"sort"
	"strings"

	"github.com/Albert-Leo-Carter/Enterprise-AI-Operations-Platform/platform/taskflow/internal/model"
)

var (
	ErrEmptyDAG      = errors.New("DAG specification must contain at least one node")
	ErrDAGCycle      = errors.New("DAG contains a cycle")
	ErrDAGInvalidDep = errors.New("DAG node references unknown dependency")
)

// ValidateAndSortDAG validates a DAGSpec and returns nodes in deterministic topological execution order.
func ValidateAndSortDAG(spec model.DAGSpec) ([]model.DAGNode, error) {
	if len(spec.Nodes) == 0 {
		return nil, ErrEmptyDAG
	}

	nodeMap := make(map[string]model.DAGNode, len(spec.Nodes))
	inDegree := make(map[string]int, len(spec.Nodes))
	adj := make(map[string][]string, len(spec.Nodes))

	for _, n := range spec.Nodes {
		id := strings.TrimSpace(n.ID)
		if id == "" {
			return nil, errors.New("DAG node id must not be empty")
		}
		if _, dup := nodeMap[id]; dup {
			return nil, fmt.Errorf("duplicate DAG node id %q", id)
		}
		n.ID = id
		nodeMap[id] = n
		inDegree[id] = 0
	}

	for _, n := range spec.Nodes {
		seenDep := make(map[string]struct{}, len(n.DependsOn))
		for _, dep := range n.DependsOn {
			depID := strings.TrimSpace(dep)
			if depID == n.ID {
				return nil, fmt.Errorf("%w: node %q depends on itself", ErrDAGCycle, n.ID)
			}
			if _, ok := nodeMap[depID]; !ok {
				return nil, fmt.Errorf("%w: node %q depends on missing node %q", ErrDAGInvalidDep, n.ID, depID)
			}
			if _, dup := seenDep[depID]; dup {
				continue
			}
			seenDep[depID] = struct{}{}
			adj[depID] = append(adj[depID], n.ID)
			inDegree[n.ID]++
		}
	}

	// Deterministic Kahn's algorithm: always pop lexicographically smallest ready node.
	var ready []string
	for id, deg := range inDegree {
		if deg == 0 {
			ready = append(ready, id)
		}
	}
	sort.Strings(ready)

	ordered := make([]model.DAGNode, 0, len(spec.Nodes))
	for len(ready) > 0 {
		curr := ready[0]
		ready = ready[1:]
		ordered = append(ordered, nodeMap[curr])

		for _, next := range adj[curr] {
			inDegree[next]--
			if inDegree[next] == 0 {
				ready = append(ready, next)
			}
		}
		sort.Strings(ready)
	}

	if len(ordered) != len(spec.Nodes) {
		return nil, ErrDAGCycle
	}
	return ordered, nil
}
