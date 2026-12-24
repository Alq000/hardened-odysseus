"""Patch 48: the system prompt Odysseus assembles for round 1 vs a later round whose tool retrieval differs (the
later round's set lacked the document tools, as in the qwen4 baseline)."""
import os, sys
sys.path.insert(0, sys.argv[1])
FIXED = ("web_search,web_fetch,private_browser,mcp__builtin_browser__*,trigger_research,youtube_tool,pdf_extract,"
         "extract_text,inspect_media,ws_*,br_*,mail_*,manage_memory,search_chats,create_document,update_document,"
         "ask_user,update_plan")   # titan's launcher default
from src import agent_loop as A
round1 = {"web_search", "web_fetch", "create_document", "update_document", "ask_user", "update_plan"}
round2 = {"web_search", "web_fetch", "ask_user", "update_plan"}
for env in ("", FIXED):
    os.environ["ODYSSEUS_FIXED_TOOLS"] = env
    for compact in (False, True):
        p1 = A._assemble_prompt(set(round1), {"private_browser"}, compact=compact)
        p2 = A._assemble_prompt(set(round2), {"private_browser"}, compact=compact)
        print(f"fixed set {'ON ' if env else 'off'} compact={compact!s:5}: identical={p1 == p2}  "
              f"Document rules in round 2: {'## Document rules' in p2}  len {len(p1)}/{len(p2)}")
