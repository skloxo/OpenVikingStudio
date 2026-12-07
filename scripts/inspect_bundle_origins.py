from pathlib import Path
import json
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _auth_helper import get_api_base_url, load_root_api_key

key = load_root_api_key()

req = urllib.request.Request(
    f"{get_api_base_url()}/api/v1/skills",
    headers={
        "Authorization": f"Bearer {key}",
        "X-API-Key": key,
    } if key else {}
)

try:
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        skills = data.get("result", {}).get("skills", [])
        print(f"Total skills returned from API: {len(skills)}")
        bundle_skills = [s for s in skills if s.get("is_bundle")]
        non_bundle_skills = [s for s in skills if not s.get("is_bundle")]
        print(f"Bundles: {len(bundle_skills)}, Non-bundles: {len(non_bundle_skills)}")
        for s in non_bundle_skills:
            print(f"  Loose skill: {s.get('name')}")
        all_scs = set()
        for b in bundle_skills:
            for sc in b.get("scenarios") or []:
                all_scs.add(sc)
                all_scs.add(sc.replace("_", "-"))
                all_scs.add(sc.replace("-", "_"))
        targets = [
            "agent-governance-guardrails",
            "capability-bundle-crystallizer",
            "clash_verge_governance",
            "deepseek-harness-ops",
            "global-agent-core",
            "web-search-pro",
        ]
        print("\nChecking Target Scenarios across all bundles:")
        for t in targets:
            print(f"  {t:32} -> in_scenarios: {t in all_scs}")
except Exception as e:
    print(f"API request failed: {e}")
