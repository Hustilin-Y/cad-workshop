### Added
- `threads.internal_thread_tube` and `external_thread_rod` put a warning in the build report for a thread under M8 or with a pitch under 1 mm: print the `thread` coupon at that size first, then pass `tested=True`. The thread coupon itself passes `tested=True`. From the book proposals (Smyth).
