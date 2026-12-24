# -*- coding: utf-8 -*-
"""把 cloud/data.json 覆盖到根目录 data.json（只动数据，不重写手机页 HTML）。

手机页 index.html 由电脑端发布、带最新 UI；云端只负责更新数据，
避免用旧版渲染器重写页面把界面改动冲掉。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(HERE, "data.json")
DST = os.path.join(ROOT, "data.json")


def signature(payload):
    clone = json.loads(json.dumps(payload, ensure_ascii=False))
    (clone.get("meta") or {}).pop("exported", None)
    return json.dumps(clone, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def main():
    with open(SRC, "r", encoding="utf-8") as f:
        payload = json.load(f)
    old_sig = None
    if os.path.exists(DST):
        try:
            with open(DST, "r", encoding="utf-8") as f:
                old_sig = signature(json.load(f))
        except Exception:
            old_sig = None
    if old_sig == signature(payload):
        print("PUBLISH_CHANGED=0")
        return 0
    with open(DST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print("PUBLISH_CHANGED=1 exported=%s total=%s"
          % ((payload.get("meta") or {}).get("exported"), (payload.get("kpi") or {}).get("total")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
