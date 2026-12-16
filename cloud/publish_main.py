# -*- coding: utf-8 -*-
"""把 cloud/data.json 发布到 main 分支（GitHub Pages 实际读取的位置）。

- 覆盖根目录 data.json
- 用 mobile_app.render 重新生成 m.html，并同步 index.html（两者保持一致）
- 仅当“除导出时间戳以外的实质数据”变化时才写文件，避免休市时每 15 分钟产生空提交
退出码：0 正常；是否有改动通过 stdout 的 PUBLISH_CHANGED=1/0 告知工作流。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "源码"))

import mobile_app  # noqa: E402

SRC = os.path.join(HERE, "data.json")


def signature(payload):
    """忽略每次都会变的 exported 时间戳，只比较实质行情/账务数据。"""
    clone = json.loads(json.dumps(payload, ensure_ascii=False))
    meta = clone.get("meta") or {}
    meta.pop("exported", None)
    return json.dumps(clone, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def main():
    with open(SRC, "r", encoding="utf-8") as f:
        payload = json.load(f)

    root_data = os.path.join(ROOT, "data.json")
    old_sig = None
    if os.path.exists(root_data):
        try:
            with open(root_data, "r", encoding="utf-8") as f:
                old_sig = signature(json.load(f))
        except Exception:
            old_sig = None

    if old_sig is not None and old_sig == signature(payload):
        print("PUBLISH_CHANGED=0 reason=no meaningful change")
        return 0

    # 1) 根目录 data.json（紧凑、与云端一致）
    with open(root_data, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    # 2) m.html / index.html（内联同一份数据，DATA_URL 仍指向 Pages 上的 data.json）
    html = mobile_app.render(payload, data_url=mobile_app.DEFAULT_DATA_URL)
    for name in ("m.html", "index.html"):
        with open(os.path.join(ROOT, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(html)

    print("PUBLISH_CHANGED=1 session=%s exported=%s"
          % (payload.get("meta", {}).get("session"), payload.get("meta", {}).get("exported")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
