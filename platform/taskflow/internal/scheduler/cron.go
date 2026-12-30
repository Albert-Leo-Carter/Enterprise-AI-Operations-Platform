package scheduler

import (
	"fmt"
	"strings"
	"time"

	"github.com/robfig/cron/v3"
)

var cronParser = cron.NewParser(cron.Minute | cron.Hour | cron.Dom | cron.Month | cron.Dow | cron.Descriptor)

// ValidateCron validates a standard 5-field cron expression or descriptor and returns its schedule.
func ValidateCron(expr string) (cron.Schedule, error) {
	trimmed := strings.TrimSpace(expr)
	if trimmed == "" {
		return nil, fmt.Errorf("cron_expr is required for CRON schedule")
	}
	sched, err := cronParser.Parse(trimmed)
	if err != nil {
		return nil, fmt.Errorf("invalid cron expression %q: %w", trimmed, err)
	}
	return sched, nil
}

// NextCronRun computes the next scheduled execution time strictly after `from`.
func NextCronRun(expr string, from time.Time) (time.Time, error) {
	sched, err := ValidateCron(expr)
	if err != nil {
		return time.Time{}, err
	}
	return sched.Next(from.UTC()).UTC(), nil
}
