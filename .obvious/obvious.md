# Autobuild guide for StateTwin

Follow `AGENTS.md` and `docs/BUILD_INSTRUCTIONS.md`. The product is defined in `docs/PRODUCT_DESIGN_SPEC.md` and the work in `docs/BACKLOG.md` and `docs/initiatives/`.

- Work only on initiatives marked **Ready** whose dependencies are done.
- One task in the initiative table is one executable and one pull request. Keep the task IDs and dependencies.
- Give the simulator and the estimator for a device to different agents.
- Claude reviews every pull request. The review is a comment titled "Claude review" and may be posted from the owner's account. Ignore older "did not complete" comments. Fix every "must fix" item, push to the same branch, and say how each was resolved. Suggestions are optional.
- Do not merge unless `ci` is green and the newest Claude review says "Approved" for the latest commit. If it says "Owner decision needed", stop and wait for the owner.
- After three "changes needed" verdicts on one pull request, stop and ask the owner.
- Never edit protected files (`.github/CODEOWNERS`) to make a check pass.
