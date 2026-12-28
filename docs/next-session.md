# Systems restart checklist

Checkpoint for 28 December 2026, local build `ecda0ab8`. Keep the focus on performance and polish.

## After the restart

- [x] Confirmed that `main` and `origin/main` matched at `2cd7135` before this performance pass.
- [x] Updated both launch paths and checked their files against the package. The private rollback test restored the previous version and then the update. The bar layout stayed unchanged.
- [x] Confirmed that the network history spans the reboot and still saves at five-minute intervals. The current day remains marked partial. Verified both graphics cards after leaving Tasks and checked Pause and Resume.
- [x] Both installed packages showed the expected build in Options on a private display. The panel held its size throughout closing. Two virtual displays passed the workspace checks.
- [x] Compared the window and helper with the original baseline and both checkpoints over 768 two-second intervals. Rechecked Apps, Services and Startup over [192 more intervals](performance.md#follow-up-on-tasks) after fixing the hidden counters.
- [x] Checked filtering, sorting, expanding and collapsing with 20,000 simulated processes, including [input during a delayed scan](performance.md#input-during-a-scan).
- [x] Checked Services at the usual refresh rate and tested keyboard navigation, shrinking lists and large text. Startup skips hidden counters. Missing readings in Services and Tasks stay distinct from zero.

## Next performance target

- [ ] Halving CPU time per refresh remains open. Start with the [process scan](performance.md#where-the-remaining-time-goes), the largest measured cost in Apps. Compare the full window and helper at the same interval. Check that new and exiting processes, access changes and reused PIDs still produce correct results before accepting an optimization.

## Experiments to avoid repeating

Holding additional process files open gave inconsistent results at two-second intervals. Skipping graphics memory did not help. A smaller scroll buffer in Services also gave mixed results. All three changes were dropped.
