# Minimal synthetic invocation

The two demonstration records are invented and independent of the contest cases. The task is to find controlled tests of ribbed coating on heat-exchanger tubes, with pressure drop reported.

Run these commands from the skill root. Choose a writable directory for the two outputs.

```sh
python3 scripts/screening.py prepare --case examples/demo-case.json --out worklist.json
python3 scripts/screening.py rank --inventory worklist.json \
  --assessments examples/demo-assessments.json --out assembled.json
python3 scripts/check_contract.py --case examples/demo-case.json --result assembled.json
```

The following excerpt is illustrative. The full output retains both decisions and their evidence.

```json
{
  "case_id": "synthetic-coating-demo",
  "status": "complete",
  "selected_keys": ["r0002"],
  "review_keys": []
}
```

Record `r0001` shares the topic words but is a review without an original pressure-drop test. Record `r0002` meets all three required conditions and takes the one available shortlist slot. See the [decision rules](decisions.md) for uncertain evidence and publication versions.
