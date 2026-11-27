import json
import pandas as pd

with open("verified_100_apps.json", "r", encoding="utf-8") as f:
    data = json.load(f)

df = pd.DataFrame(data)

print("=" * 50)
print(f"TOTAL APPS PROCESSED: {len(df)}")
print("=" * 50)

print("\n1. BUILDABILITY VERDICT BREAKDOWN:")
print(df["buildability_verdict"].value_counts())

print("\n2. ACCESS TYPE (SELF-SERVE VS GATED):")
print(df["access_type"].value_counts())

print("\n3. AUTH METHODS FREQUENCY:")
auth_exploded = df.explode("auth_methods")
print(auth_exploded["auth_methods"].value_counts())

print("\n4. VERIFICATION LOOP PERFORMANCE (PASS 1 VS PASS 2):")
print(df["verification_status"].value_counts())

print("\n5. EXISTING MCP SERVERS FOUND:")
mcp_df = df[df["existing_mcp"].str.contains("Yes", case=False, na=False)]
print(f"Total with existing MCP: {len(mcp_df)}")
for _, r in mcp_df.iterrows():
    print(f"  - {r['app_name']}: {r['existing_mcp']}")

print("\n6. CATEGORY BREAKDOWN (READY TODAY COUNT):")
ready_by_cat = df.groupby("category")["buildability_verdict"].apply(
    lambda s: f"{(s == 'Ready Today').sum()}/{len(s)} Ready Today"
)
print(ready_by_cat)

# Export a 15-app sample (10 evenly spaced + 5 known edge cases) for quick human spot-check
edge_ids = [5, 58, 84, 91, 98] # Twenty (OSS), Sherlock (CLI), Paygent, NotebookLM, Mermaid CLI
sample_ids = sorted(list(set([1, 12, 21, 31, 41, 51, 61, 71, 81, 95] + edge_ids)))
sample_df = df[df["app_id"].isin(sample_ids)][
    ["app_id", "app_name", "auth_methods", "access_type", "buildability_verdict", "pass1_verdict", "verification_status", "evidence_url"]
]
sample_df.to_json("audit_sample_15.json", orient="records", indent=2)
print("\nSaved 15-app verification sample to audit_sample_15.json!")