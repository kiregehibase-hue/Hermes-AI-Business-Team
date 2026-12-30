"""Durable YouTube resumable uploads. Session URLs are private credentials."""
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
CHUNK = 8 * 1024 * 1024

def session_url(value):
    u = urlsplit(value or "")
    if u.scheme != "https" or u.username or u.password or u.port not in (None, 443):
        raise ValueError("invalid_upload_session")
    if not (u.hostname == "www.googleapis.com" and u.path.startswith("/upload/youtube/")):
        raise ValueError("invalid_upload_session")
    return value

def open_ledger(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("pragma journal_mode=WAL")
    c.execute("""create table if not exists uploads(
        wid text primary key, sha text not null, state text not null,
        session text, video_id text, privacy text)""")
    c.commit()
    return c

def upload(transport, ledger, wid, sha, video, body, reconcile):
    """Transport has request(method,url,**kwargs). Never repeat an uncertain insert."""
    size = video.stat().st_size
    if not size:
        raise ValueError("empty_video")
    with closing(open_ledger(ledger)) as c:
        row = c.execute("select * from uploads where wid=?", (wid,)).fetchone()
        if row and row["sha"] != sha:
            raise ValueError("upload_identity_changed")
        if row and row["video_id"]:
            return {"video_id": row["video_id"], "privacy": row["privacy"]}
        if not row:
            c.execute("insert into uploads(wid,sha,state) values(?,?,'initiating')", (wid, sha))
            c.commit()
            response = transport.request(
                "POST", UPLOAD, params={"uploadType":"resumable","part":"snippet,status"},
                json=body, headers={"X-Upload-Content-Length":str(size),
                                    "X-Upload-Content-Type":"video/mp4"},
                allow_redirects=False, timeout=60)
            if response.status_code not in (200, 201):
                raise RuntimeError("upload_initiation_uncertain")
            uri = session_url(response.headers.get("Location"))
            c.execute("update uploads set session=?,state='session' where wid=?", (uri,wid))
            c.commit()
        else:
            uri = row["session"]
            if not uri:
                found = reconcile(wid)
                if found:
                    c.execute("update uploads set state='complete',video_id=?,privacy=? where wid=?",
                              (found["video_id"],found["privacy"],wid)); c.commit()
                    return found
                raise RuntimeError("upload_outcome_uncertain")
            uri = session_url(uri)
        # Always ask the server for the committed offset, including after a crash.
        response = transport.request("PUT", uri, data=b"", headers={
            "Content-Length":"0","Content-Range":f"bytes */{size}"},
            allow_redirects=False, timeout=60)
        while True:
            if response.status_code in (200, 201):
                result = response.json()
                vid = result.get("id")
                privacy = result.get("status",{}).get("privacyStatus")
                if not isinstance(vid,str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}",vid):
                    raise RuntimeError("upload_outcome_uncertain")
                c.execute("update uploads set state='complete',video_id=?,privacy=? where wid=?",
                          (vid,privacy,wid)); c.commit()
                return {"video_id":vid,"privacy":privacy}
            if response.status_code != 308:
                found = reconcile(wid)
                if found:
                    c.execute("update uploads set state='complete',video_id=?,privacy=? where wid=?",
                              (found["video_id"],found["privacy"],wid)); c.commit()
                    return found
                raise RuntimeError("upload_outcome_uncertain")
            ran = response.headers.get("Range")
            match = re.fullmatch(r"bytes=0-(\d+)", ran or "")
            if ran and not match:
                raise RuntimeError("invalid_upload_offset")
            offset = int(match.group(1))+1 if match else 0
            if offset >= size:
                raise RuntimeError("upload_outcome_uncertain")
            with video.open("rb") as stream:
                stream.seek(offset); data = stream.read(CHUNK)
            response = transport.request("PUT", uri, data=data, headers={
                "Content-Type":"video/mp4","Content-Length":str(len(data)),
                "Content-Range":f"bytes {offset}-{offset+len(data)-1}/{size}"},
                allow_redirects=False, timeout=120)
            # Refuse a non-progressing server response rather than loop forever.
            if response.status_code == 308:
                next_range = re.fullmatch(r"bytes=0-(\d+)",response.headers.get("Range",""))
                if not next_range or int(next_range.group(1))+1 <= offset:
                    raise RuntimeError("upload_not_progressing")
