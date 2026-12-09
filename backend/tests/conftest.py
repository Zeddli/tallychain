import os

# tests never call the CodeBuddy CLI (slow, needs a login); rule-based text only
os.environ.setdefault("TALLY_AI_CLI", "0")
