# V05-study Exercise Report

Six checks passed under Python 3.9 and 3.15. The suite covers policy.require without a job, unchanged evidence snapshots, unrelated read changes that keep evidence, deleted table invalidation cascading through two dependencies, incompatible verifier and environment references, and revocation after an earlier evaluation.

The deletion and verifier/environment cases use evidence.evaluate to model synthetic drift. They report reasons reads, dependency, verifier_ref, and environment_ref and require combined tree verification. The revocation case also calls evidence.evaluate with revoked=True, which is synthetic. It separately proves actual withdrawal through authority.Authority on a temporary SQLite database. A guarded action succeeds before auth.revoke and raises PermissionError with unissued_or_revoked afterward. The synthetic revoked assessment clears surviving evidence and requires full validation.

Limits remain. The SQLite check uses one process, one project, one owner, and a temporary directory. It does not establish concurrent revocation, external delivery safety, durable deployment behavior, or multi actor policy behavior. Evidence evaluation does not prove correctness of fingerprints or dependencies. The passing checks are bounded to the supplied scenarios and Python versions.
