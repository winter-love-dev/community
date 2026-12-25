// Operator ABI 1. Import-free, deterministic filters. Caller owns all handles.
// The module sees flags and counts, never account credentials or input text.
enum { ISSUE = 1, FAILED_CHECK = 2, BRIEF = 3 };
enum { SKIP = 0, RUN = 1, HOLD = 2 };
unsigned api(void) { return 1; }
unsigned decide(unsigned job, unsigned fresh, unsigned failed, unsigned waiting,
                unsigned enabled, unsigned limited) {
    if (!enabled || job < ISSUE || job > BRIEF) return SKIP;
    if ((job == ISSUE && !fresh) || (job == FAILED_CHECK && !failed) ||
        (job == BRIEF && !(fresh || failed || waiting))) return SKIP;
    return limited ? HOLD : RUN;
}
unsigned include(unsigned job, unsigned is_new, unsigned is_failed, unsigned needs_reply) {
    if (job == ISSUE) return is_new && needs_reply;
    if (job == FAILED_CHECK) return is_failed;
    return job == BRIEF && (is_new || is_failed || needs_reply);
}
