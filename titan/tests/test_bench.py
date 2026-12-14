from bench import percentile, summarize


def test_percentile():
    assert percentile([10, 20, 30, 40, 50], 0.50) == 30
    assert percentile([], 0.50) is None


def test_summarize():
    jobs = [
        {"status": "completed", "duration_seconds": 2.0, "total_tokens": 10},
        {"status": "completed", "duration_seconds": 4.0, "total_tokens": 20},
        {"status": "failed", "duration_seconds": 1.0, "total_tokens": 5},
    ]

    stats = summarize(jobs, 10.0)

    assert stats["total"] == 3
    assert stats["completed"] == 2
    assert stats["failed"] == 1
    assert stats["failure_rate_percent"] == 33.33
    assert stats["avg_duration_seconds"] == 2.33
    assert stats["total_tokens"] == 35
    assert stats["throughput_jobs_per_second"] == 0.3
