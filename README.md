# Half-hour workflow clock

The clock reserves checks at 07 and 37 minutes past the hour from 08:07 through 21:37 Japan time. It reserves the next check before triggering the configured workflow. GitHub's daily schedule can also restart a stopped chain. If a runner starts late, the clock skips expired slots and keeps future reservations aligned with the clock.

Use environments named `half-hour` and `overnight` with GitHub wait timers of 28 and 622 minutes, respectively. The `connection` environment needs the encrypted secrets `CLOCK_TARGET` (an `owner/repository/workflow.yml` address) and `CLOCK_TARGET_TOKEN` (a fine-grained GitHub token with Actions read and write permission on that repository). The target must accept `verify` and `run` as values of its `mode` input on `main`.

Run the clock with `verify` to test the connection. Set the repository variable `CLOCK_ENABLED` to `true` and run the clock with `start` to reserve the first check. Changing the variable to `false` stops the chain as the next reservation wakes up.
