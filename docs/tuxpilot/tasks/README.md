# Worker task specs

Each file `NN-<name>.md` is a self-contained spec handed to a worker thread. Workers commit on their
own branch/tree, never push, and report using the checklist at the end of the spec. The lead reviews,
tests and merges.
