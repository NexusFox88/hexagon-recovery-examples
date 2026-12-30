// This test is loaded into Octo with go test -overlay. No checkout edits.
package http

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/juancavallotti/octo/runtime/core"
	"github.com/juancavallotti/octo/runtime/types"
)

type progressRow struct {
	Position int    `json:"position"`
	Kind     string `json:"kind"`
	Step     int    `json:"step"`
}

func followProgress(msg *types.Message, stream *sseStream, ledger string) error {
	query, ok := msg.Variables["query"].(map[string]any)
	if !ok {
		return errors.New("missing query")
	}
	raw, _ := query["after"].(string)
	pos, err := strconv.Atoi(raw)
	if err != nil || pos < 0 {
		return errors.New("missing after")
	}
	if err := stream.emit(msg, frame{event: "connected", data: raw}); err != nil {
		return nil
	}
	client := http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{DisableKeepAlives: true}}
	for {
		select {
		case <-stream.done:
			return nil
		case <-time.After(80 * time.Millisecond):
		}
		res, err := client.Get(ledger + "?after=" + strconv.Itoa(pos))
		if err != nil {
			return err
		}
		var rows []progressRow
		err = json.NewDecoder(res.Body).Decode(&rows)
		res.Body.Close()
		if err != nil || res.StatusCode != 200 {
			return errors.New("cannot read committed progress")
		}
		for _, r := range rows {
			if r.Position != pos+1 {
				return errors.New("gap in run history")
			}
			data, _ := json.Marshal(r)
			if err := stream.emit(msg, frame{data: string(data)}); err != nil {
				return nil
			}
			pos = r.Position
			if r.Kind == "run.completed" {
				return nil
			}
		}
	}
}

func TestTwoBrowserReaders(t *testing.T) {
	dir := os.Getenv("READER_TRIAL_DIR")
	if dir == "" {
		t.Skip("start from tabs.py")
	}
	ledger := os.Getenv("READER_TRIAL_URL")
	parsed, err := url.Parse(ledger)
	if err != nil || parsed.Scheme != "http" || parsed.Hostname() != "127.0.0.1" || !strings.HasPrefix(parsed.Path, "/events/") {
		t.Fatal("expected local ledger")
	}
	c, base := startConnector(t, nil)
	out := newSource(t, c, sseRoute(map[string]any{
		"maxDuration": "1300ms", "heartbeat": "250ms", "closeOnComplete": false,
	}))
	var readers sync.WaitGroup
	stop := time.NewTicker(50 * time.Millisecond)
	defer stop.Stop()
	timeout := time.After(75 * time.Second)
	if err := os.WriteFile(filepath.Join(dir, "url"), []byte(base), 0600); err != nil {
		t.Fatal(err)
	}
	for {
		select {
		case <-timeout:
			t.Fatal("browser trial timed out")
		case <-stop.C:
			if _, err := os.Stat(filepath.Join(dir, "done")); err == nil {
				readers.Wait()
				return
			}
		case msg := <-out:
			st := streamFrom(c, msg)
			readers.Add(1)
			go func() {
				defer readers.Done()
				if err := followProgress(msg, st, ledger); err != nil {
					t.Error(err)
				}
				st.close()
				core.DefaultEventBus().Publish(types.FlowEvent{Kind: types.FlowEventCompleted, Result: msg, EventID: msg.EventID, OccurredAt: time.Now()})
			}()
		}
	}
}
