# Blue-green deployment lab

Rehearse moving live HTTP requests from one app version to another, then keeping or rolling back that switch. The CLI starts two tiny application servers and one stable front door on ephemeral `127.0.0.1` ports. The front door makes actual HTTP requests to whichever backend is active.

## Try it

Requires Python 3.10+ and a runtime that permits loopback sockets. No dependencies, Docker, credentials, or external traffic.

```sh
python deployment.py demo.example.json
python deployment.py demo.example.json --json
python -m unittest -v
```

The example first sees blue 1.0.0, then routes a real request to green 1.1.0. A later green readiness check returns 503, so the front door moves back to blue and confirms 1.0.0 again. The **exit code is 1 on purpose**. This is a controlled failure from the fixture, not random timing or a real outage.

| Exit | Meaning |
|---|---|
| 0 | Green passes preflight and both post-switch checks |
| 1 | Green is blocked or rolled back; blue remains active |
| 2 | Invalid input or rehearsal could not complete |

### Practice

1. Copy the scenario and change only `green_post_cutover_ready` to `true`. Predict the active color, then run it with `--json`.
2. Now set `green_ready` to `false`. Confirm that the event list has no switch and that the front door still sees blue.
3. Set both readiness flags to `true` but `green_serves` to `false`. Explain why a successful readiness endpoint is not sufficient to promote a release.

Everything is temporary and read-only apart from ephemeral sockets. The planned observation is one explicit probe, not a time-based soak. This does not model production concurrency, draining, sessions, databases, durable deployment state, or deploy software.
