"""Runner-independent capacity contract shared by dispatch and native proofs."""

DEFAULT_JOBS = 2
WORKER_CHOICES = (1, 2)
JOB_CHOICES = (1, 2, 4)
MAX_NINJA_SLOTS = 4


def validate_dimensions(workers, jobs):
    if type(workers) is not int or workers not in WORKER_CHOICES:
        raise ValueError("controlled build workers must be 1 or 2")
    if type(jobs) is not int or jobs not in JOB_CHOICES:
        raise ValueError("controlled CMake jobs must be 1, 2, or 4")
    # Validate the request, not the pool size after selecting actual targets.
    if workers * jobs > MAX_NINJA_SLOTS:
        raise ValueError("controlled builds permit at most four nominal Ninja slots (workers × jobs); "
                         "select one worker for four CMake jobs")
