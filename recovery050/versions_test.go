// SPDX-FileCopyrightText: 2027 Mikhail
// SPDX-License-Identifier: GPL-3.0-only

package run

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

// Use the real journal and reader. Only export the local sequence numbers.
func TestVersionCursors(t *testing.T) {
	var all [][]int
	for range 2 {
		folder := t.TempDir()
		j := newJournal(nil)
		if err := j.saveTo(filepath.Join(folder, logFile)); err != nil {
			t.Fatal(err)
		}
		j.begin("test")
		j.say("test", "private fixture text")
		if err := j.close(); err != nil {
			t.Fatal(err)
		}
		tail, err := OpenLog(folder)
		if err != nil {
			t.Fatal(err)
		}
		rows, err := tail.Next()
		tail.Close()
		if err != nil {
			t.Fatal(err)
		}
		var ids []int
		for _, row := range rows {
			ids = append(ids, row.Number)
		}
		all = append(all, ids)
	}
	data, err := json.Marshal(all)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(os.Getenv("VERSION_ROWS"), data, 0600); err != nil {
		t.Fatal(err)
	}
}
