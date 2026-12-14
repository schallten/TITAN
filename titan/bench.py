import argparse
import time

import httpx


TERMINAL_STATUSES = ["completed", "failed", "cancelled", "timed_out"]


def submit_job(base_url, task):
    response = httpx.post(
        base_url + "/jobs",
        json={"task": task},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["id"]


def get_jobs(base_url):
    response = httpx.get(base_url + "/jobs", timeout=30)
    response.raise_for_status()
    return response.json()


def wait_for_jobs(base_url, job_ids, poll_seconds):
    while True:
        jobs = get_jobs(base_url)
        tracked = []

        for job in jobs:
            if job["id"] in job_ids:
                tracked.append(job)

        done = 0
        for job in tracked:
            if job["status"] in TERMINAL_STATUSES:
                done += 1

        if done == len(job_ids):
            return tracked

        time.sleep(poll_seconds)


def percentile(values, percent):
    if len(values) == 0:
        return None

    ordered = sorted(values)
    index = int((len(ordered) - 1) * percent)
    return ordered[index]


def summarize(jobs, elapsed_seconds):
    completed = 0
    failed = 0
    cancelled = 0
    timed_out = 0
    durations = []
    tokens = 0

    for job in jobs:
        status = job["status"]

        if status == "completed":
            completed += 1
        elif status == "failed":
            failed += 1
        elif status == "cancelled":
            cancelled += 1
        elif status == "timed_out":
            timed_out += 1

        duration = job.get("duration_seconds")
        if duration is not None:
            durations.append(duration)

        job_tokens = job.get("total_tokens")
        if job_tokens is not None:
            tokens += job_tokens

    total = len(jobs)
    failure_rate = 0
    if total > 0:
        failure_rate = round(((failed + timed_out) / total) * 100, 2)

    average_duration = None
    if len(durations) > 0:
        average_duration = round(sum(durations) / len(durations), 2)

    throughput = 0
    if elapsed_seconds > 0:
        throughput = round(total / elapsed_seconds, 3)

    return {
        "total": total,
        "completed": completed,
        "failed": failed,
        "cancelled": cancelled,
        "timed_out": timed_out,
        "failure_rate_percent": failure_rate,
        "elapsed_seconds": round(elapsed_seconds, 2),
        "throughput_jobs_per_second": throughput,
        "avg_duration_seconds": average_duration,
        "p50_duration_seconds": percentile(durations, 0.50),
        "p95_duration_seconds": percentile(durations, 0.95),
        "total_tokens": tokens,
    }


def run_benchmark(base_url, count, task, poll_seconds):
    print("")
    print("=== benchmark: " + str(count) + " jobs ===")

    job_ids = []
    start_time = time.time()

    for i in range(count):
        job_id = submit_job(base_url, task)
        job_ids.append(job_id)
        print("submitted", i + 1, "/", count, job_id)

    jobs = wait_for_jobs(base_url, job_ids, poll_seconds)
    elapsed_seconds = time.time() - start_time

    stats = summarize(jobs, elapsed_seconds)

    print("total:", stats["total"])
    print("completed:", stats["completed"])
    print("failed:", stats["failed"])
    print("timed_out:", stats["timed_out"])
    print("failure_rate_percent:", stats["failure_rate_percent"])
    print("elapsed_seconds:", stats["elapsed_seconds"])
    print("throughput_jobs_per_second:", stats["throughput_jobs_per_second"])
    print("avg_duration_seconds:", stats["avg_duration_seconds"])
    print("p50_duration_seconds:", stats["p50_duration_seconds"])
    print("p95_duration_seconds:", stats["p95_duration_seconds"])
    print("total_tokens:", stats["total_tokens"])

    return stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--counts", default="1,5")
    parser.add_argument(
        "--task",
        default="Create a file called hello.py that prints hello and then run it.",
    )
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    args = parser.parse_args()

    counts = []
    for part in args.counts.split(","):
        part = part.strip()
        if part != "":
            counts.append(int(part))

    print("base_url:", args.base_url)
    print("counts:", counts)
    print("task:", args.task)

    results = []
    for count in counts:
        stats = run_benchmark(args.base_url, count, args.task, args.poll_seconds)
        results.append({"count": count, "stats": stats})

    print("")
    print("=== summary ===")
    for item in results:
        stats = item["stats"]
        print(
            "count=" + str(item["count"]),
            "completed=" + str(stats["completed"]),
            "failed=" + str(stats["failed"]),
            "avg_s=" + str(stats["avg_duration_seconds"]),
            "p95_s=" + str(stats["p95_duration_seconds"]),
            "elapsed_s=" + str(stats["elapsed_seconds"]),
            "throughput=" + str(stats["throughput_jobs_per_second"]),
        )


if __name__ == "__main__":
    main()
