from pathlib import Path
import runpy


def test_login_limits_apply_only_to_managed_identities(tmp_path):
    script = Path(__file__).parents[1] / "deploy/isolation/rain-member-slices"
    marker = "misty-staging=550e8400-e29b-41d4-a716-446655440000"
    entries = [
        f"msty-alice:x:30001:30001:{marker}:/home/msty-alice:/bin/bash",
        f"utmist:x:1000:1000:{marker}:/home/utmist:/bin/bash",
        "msty-similar:x:30002:30002:unmanaged:/home/msty-similar:/bin/bash",
    ]
    runpy.run_path(str(script))["generate"]("\n".join(entries), tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["user-30001.slice.d"]
    assert (tmp_path / "user-30001.slice.d/50-rain-login.conf").readlink() == Path("/usr/local/lib/rain/member-login.conf")
