# Two tabs, one worker

A browser tab can disappear while the worker is still busy. [This test](tabs.py) gives Octo's SSE connector a 1.3 second connection limit. A separate Python process computes a checksum in seven steps. On [Linux](https://github.com/NexusFox88/hexagon-recovery-examples/actions/runs/52673401583/job/163009846786) the test took 7.2 seconds.

1. Tab A closes at event 3. Tab B reconnects through several stream timeouts, then closes at 7.
2. A comes back at 3, reaches 8 and closes again. The worker finishes with both tabs gone.
3. A asks for events after 8 and B asks for events after 7. Each tab must show the same ten records, including one claim and one completion. The test also checks the digest.

Each tab has its own storage key. The browser opens a new `EventSource` with `?after=` set to the last saved position. [The Go test](reader_test.go) uses Octo's HTTP connector and a loopback reader backed by Hexagon history. A Go overlay keeps the checkout clean. The test uses a small viewer and a paced worker. It doesn't run the Dr. Octo application or change its disconnect policy.

## Run it

[Choose Octo in a fork](../README.md#agent-recovery-examples) or follow the local setup there. The Linux job uses Go 1.27.5 with the race detector, a C compiler and Chromium. If you're missing browser libraries on Linux, use Playwright's `--with-deps` installation option.

```sh
git clone --no-checkout https://github.com/juancavallotti/octo.git octo-src
git -C octo-src checkout --detach 8506a8a094335f6742d0879a5ca940cbfb7461de
python -m pip install playwright==1.61.0
python -m playwright install chromium --only-shell
python octo/tabs.py octo-src
```

Intermediate reconnect positions vary with timing. Check the final two positions, event order and claim count.
