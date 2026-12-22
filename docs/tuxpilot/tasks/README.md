# Worker task specs

Each file `NN-<name>.md` is a self-contained spec handed to a worker thread. Workers commit on their
own branch/tree, never push, and report using the checklist at the end of the spec. The lead reviews,
tests and merges.

Every spec carries this rule verbatim: "Never write personal names or aliases of the owner or the assistant
anywhere; identity is preconfigured, check `git config user.email`."
