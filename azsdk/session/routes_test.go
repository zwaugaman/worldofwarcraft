package session

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"github.com/pthm/leeroy/azsdk/navigation"
	"github.com/pthm/leeroy/azsdk/pathfinding"
	"github.com/pthm/leeroy/azsdk/types"
)

type cancellableNavigator struct {
	blockedMovementNavigator
	calls atomic.Int32
}

func (n *cancellableNavigator) FindPathContext(ctx context.Context, _ uint32, a, b navigation.Point3D) (*navigation.PathResult, error) {
	if n.calls.Add(1) == 1 {
		close(n.entered)
		<-ctx.Done()
		return nil, ctx.Err()
	}
	return &navigation.PathResult{Found: true, Points: []navigation.Point3D{a, b}}, nil
}

func TestMovementCancellationReleasesPlanner(t *testing.T) {
	b := testBot()
	defer b.lua.Close()
	n := &cancellableNavigator{blockedMovementNavigator: blockedMovementNavigator{entered: make(chan struct{})}}
	b.nav = n
	b.setupMovementRequests()
	first := b.moves.start(1, "first", "", types.Position{X: 100})["id"].(int)
	select {
	case <-n.entered:
	case <-time.After(time.Second):
		t.Fatal("planner did not start")
	}
	second := b.moves.start(2, "second", "", types.Position{X: 200})["id"].(int)
	b.moves.cancel(first)
	waitMovement(t, func() bool {
		o, _ := b.moves.snapshot()
		return o != nil && o.RequestID == second && o.Phase == "walking"
	})
	if !b.IsMoving() || n.calls.Load() != 2 {
		t.Fatal("next owner did not acquire the real movement controller")
	}
}

func TestRouteGateCancellation(t *testing.T) {
	b := testBot()
	defer b.lua.Close()
	n := &cancellableNavigator{blockedMovementNavigator: blockedMovementNavigator{entered: make(chan struct{})}}
	b.nav = n
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { _, err := b.findPath(ctx, 0, navigation.Point3D{}, navigation.Point3D{}); done <- err }()
	<-n.entered
	wait, stop := context.WithTimeout(context.Background(), 10*time.Millisecond)
	defer stop()
	if _, err := b.findPath(wait, 0, navigation.Point3D{}, navigation.Point3D{}); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("waiting route: %v", err)
	}
	if n.calls.Load() != 1 {
		t.Fatal("session ran simultaneous queries")
	}
	cancel()
	if err := <-done; !errors.Is(err, context.Canceled) {
		t.Fatalf("active route: %v", err)
	}
	if _, err := b.findPath(context.Background(), 0, navigation.Point3D{}, navigation.Point3D{}); err != nil {
		t.Fatal(err)
	}
}

type reachBudgetNavigator struct {
	blockedMovementNavigator
	err   error
	calls int
}

func (n *reachBudgetNavigator) FindPathContext(_ context.Context, _ uint32, a, b navigation.Point3D) (*navigation.PathResult, error) {
	n.calls++
	if n.err != nil {
		return nil, n.err
	}
	return &navigation.PathResult{Found: true, Points: []navigation.Point3D{a, b}}, nil
}

func TestReachBudgetExpiryRemainsUnknown(t *testing.T) {
	for _, beforeEntry := range []bool{true, false} {
		name := "backend deadline exceeded"
		if beforeEntry {
			name = "budget expired before navigator entry"
		}
		t.Run(name, func(t *testing.T) {
			b := testBot()
			defer b.lua.Close()
			n := &reachBudgetNavigator{err: context.DeadlineExceeded}
			b.nav = n
			reach := b.newReach()
			// Cache/error semantics must not depend on reaching the backend in
			// ten milliseconds, or on the recovery query winning a 60ms race.
			// Real deadline propagation/cancellation is covered by the tests above.
			reach.deadline = time.Now().Add(time.Hour)
			wantCalls := 1
			if beforeEntry {
				reach.deadline = time.Now().Add(-time.Hour)
				wantCalls = 0
			}
			_, distance, reachable := reach.of(1, 10, 0, 0, 0)
			if distance != nil || reachable != nil || len(b.pathCache) != 0 || len(b.routeCache) != 0 || n.calls != wantCalls {
				t.Fatalf("expired route: distance=%v reachable=%v reach cache=%d route cache=%d backend calls=%d, want %d", distance, reachable, len(b.pathCache), len(b.routeCache), n.calls, wantCalls)
			}
			// The next query is explicitly healthy, whether or not the expired
			// query entered the navigator. Do not assign failure by call ordinal.
			n.err = nil
			retry := b.newReach()
			retry.deadline = time.Now().Add(time.Hour)
			_, distance, reachable = retry.of(1, 10, 0, 0, 0)
			if distance == nil || *distance != 10 || reachable == nil || !*reachable || n.calls != wantCalls+1 || len(b.pathCache) != 1 || len(b.routeCache) != 1 {
				t.Fatalf("subsequent route: distance=%v reachable=%v reach cache=%d route cache=%d backend calls=%d, want %d", distance, reachable, len(b.pathCache), len(b.routeCache), n.calls, wantCalls+1)
			}
		})
	}
}

type clearanceNavigator struct {
	blockedMovementNavigator
	state   string
	partial bool
	calls   int
}

func (n *clearanceNavigator) FindPathContext(_ context.Context, _ uint32, a, b navigation.Point3D) (*navigation.PathResult, error) {
	n.calls++
	return &navigation.PathResult{Found: n.state == "clear", Partial: n.partial, Points: []navigation.Point3D{a, b}, Collision: &pathfinding.CollisionCheck{State: n.state}}, nil
}

func TestReachUnknownAndPartialDoNotCertifyArrival(t *testing.T) {
	b := testBot()
	defer b.lua.Close()
	n := &clearanceNavigator{state: "unknown"}
	b.nav = n
	_, distance, reachable := b.newReach().of(1, 10, 0, 0, 0)
	if distance != nil || reachable != nil || len(b.pathCache) != 0 {
		t.Fatal("unknown collision cached as unreachable")
	}
	n.state = "clear"
	n.partial = true
	_, distance, reachable = b.newReach().of(1, 10, 0, 0, 0)
	if distance != nil || reachable == nil || *reachable {
		t.Fatal("partial path certified arrival")
	}
	n.partial = false
	_, _, reachable = b.newReach().of(1, 10, 0, 2, 0)
	if reachable == nil || !*reachable || n.calls != 3 {
		t.Fatal("nearby floor reused cached verdict")
	}
}
