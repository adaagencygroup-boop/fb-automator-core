# -*- coding: utf-8 -*-
"""
File: modules/module_05_page_manager/routes_oauth_callback.py
FastAPI router phục vụ trang callback OAuth cho Meta Facebook.
Lắng nghe tại GET /oauth/meta/callback và POST /api/pages/web-oauth/callback-submit.
Tương thích cả môi trường Desktop App (.exe) lẫn Web Dev.
"""
import json
from typing import Optional
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import requests

from . import meta_web
from .meta_config import GRAPH_API_VERSION, credentials, callback_url

router = APIRouter(tags=["OAuth Meta Callback"])


def _callback_response(content):
    return HTMLResponse(content=content, headers={
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex, nofollow, noarchive, nosnippet",
    })


class CallbackSubmitBody(BaseModel):
    state: str
    access_token: str = ""
    error: str = ""


CALLBACK_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Kết nối Facebook - ADA Facebook Automator</title>
  <style>
    * { box-sizing: border-box; }
    html, body { min-height: 100%; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      background: radial-gradient(ellipse at 50% 0%, #e8f2ff 0%, #f6f9ff 42%, #f8fafc 100%);
      color: #172033;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px;
    }
    .card {
      position: relative;
      overflow: hidden;
      background: rgba(255, 255, 255, 0.97);
      border: 1px solid #e3eaf4;
      border-radius: 24px;
      padding: 42px 40px 30px;
      max-width: 500px;
      width: 100%;
      text-align: center;
      box-shadow: 0 28px 80px rgba(30, 64, 112, .12), 0 3px 12px rgba(15, 23, 42, .04);
    }
    .card::before { content: ""; position: absolute; inset: 0 0 auto; height: 4px; background: linear-gradient(90deg, #0866ff, #59a7ff); }
    .brand { display: inline-flex; align-items: center; gap: 9px; margin-bottom: 30px; color: #475569; font-size: 13px; font-weight: 650; }
    .brand-mark { width: 26px; height: 26px; flex: none; object-fit: contain; }
    .icon-wrapper {
      width: 66px;
      height: 66px;
      display: grid;
      place-items: center;
      margin: 0 auto 18px;
      border-radius: 20px;
      font-size: 29px;
      font-weight: 700;
    }
    .icon-loading {
      background: #eff6ff;
      border: 0;
    }
    .icon-loading::after { content: ""; width: 30px; height: 30px; border: 3px solid #bfdbfe; border-top-color: #1877f2; border-radius: 50%; animation: spin .8s linear infinite; }
    .icon-success {
      background: #ecfdf5;
      color: #059669;
    }
    .icon-error {
      background: #fef2f2;
      color: #dc2626;
    }
    h2 { margin: 0 0 12px; color: #172033; font-size: clamp(21px, 4vw, 25px); line-height: 1.3; font-weight: 750; letter-spacing: -.025em; }
    p { max-width: 390px; margin: 0 auto 18px; color: #526176; font-size: 15px; line-height: 1.7; }
    .badge {
      display: none;
    }
    .btn-close {
      min-height: 44px;
      padding: 0 22px;
      border-radius: 11px;
      background: #1877f2;
      color: #fff;
      font: inherit;
      font-size: 14px;
      font-weight: 700;
      cursor: pointer;
      border: 0;
      box-shadow: 0 5px 12px rgba(24, 119, 242, .2);
      transition: background .15s, transform .15s;
    }
    .btn-close:hover { background: #0866d8; transform: translateY(-1px); }
    .btn-close:focus-visible { outline: 3px solid #93c5fd; outline-offset: 3px; }
    .actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; margin-top: 22px; }
    .btn-open, .btn-close-secondary {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 44px;
      padding: 0 20px;
      border: 1px solid #dbe4f0;
      border-radius: 11px;
      color: #334155;
      background: #fff;
      font: inherit;
      font-size: 14px;
      font-weight: 700;
      text-decoration: none;
      cursor: pointer;
    }
    .btn-open { border-color: #1877f2; background: #1877f2; color: #fff; box-shadow: 0 5px 12px rgba(24,119,242,.2); }
    .btn-open:hover { background: #0866d8; }
    .btn-close-secondary:hover { background: #f8fafc; }
    .fallback-note { margin: 12px auto 0; color: #748196; font-size: 12px; }
    .security { display: flex; align-items: center; justify-content: center; gap: 7px; margin-top: 27px; color: #94a3b8; font-size: 11px; }
    .security span { color: #22c55e; font-size: 8px; }
    @keyframes spin { to { transform: rotate(360deg); } }
    @media (max-width: 520px) { body { padding: 16px; } .card { padding: 34px 22px 24px; border-radius: 20px; } .brand { margin-bottom: 25px; } }
    @media (prefers-reduced-motion: reduce) { .icon-loading::after { animation-duration: 2s; } .btn-close { transition: none; } }
  </style>
</head>
<body>
  <div class="card">
    <div class="brand"><img class="brand-mark" src="data:image/png;base64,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" alt=""><span>ADA Facebook Automator</span></div>
    <div id="icon" class="icon-wrapper icon-loading"></div>
    <h2 id="title">Đang xác thực tài khoản…</h2>
    <p id="msg">Vui lòng chờ trong giây lát, hệ thống đang đồng bộ kết nối với phần mềm.</p>
    <div id="success-actions" class="actions" style="display: none;">
      <a class="btn-open" href="fbautomator://open/module-5">Mở ứng dụng</a>
      <button class="btn-close-secondary" onclick="window.close()">Đóng cửa sổ</button>
    </div>
    <p id="fallback-note" class="fallback-note" style="display: none;">Nếu ứng dụng chưa mở, hãy mở ứng dụng từ màn hình desktop.</p>
    <div id="close-action" class="actions" style="display: none;">
      <button class="btn-close" onclick="window.close()">Đóng cửa sổ</button>
    </div>
    <div class="security"><span aria-hidden="true">●</span> Kết quả xác thực được chuyển an toàn về ứng dụng</div>
  </div>

  <script>
    (async function() {
      const hash = window.location.hash.slice(1);
      const search = window.location.search.slice(1);
      const params = new URLSearchParams(hash || search);
      
      const state = params.get("state") || "";
      const token = params.get("access_token") || "";
      const error = params.get("error") || params.get("error_description") || "";
      
      const icon = document.getElementById("icon");
      const title = document.getElementById("title");
      const msg = document.getElementById("msg");
      const successActions = document.getElementById("success-actions");
      const closeAction = document.getElementById("close-action");
      const fallbackNote = document.getElementById("fallback-note");

      if (!state) {
        icon.className = "icon-wrapper icon-error";
        icon.innerHTML = "&#10006;";
        title.innerText = "Kết nối chưa hoàn tất";
        msg.innerText = error ? "Bạn đã hủy hoặc từ chối cấp quyền Facebook. Hãy quay lại ứng dụng, mở mục Quản lý Page và bấm Kết nối Facebook để thử lại." : "Phiên kết nối đã hết hoặc không còn hợp lệ. Hãy quay lại ứng dụng, mở mục Quản lý Page và bấm Kết nối Facebook để bắt đầu lại.";
        closeAction.style.display = "flex";
        return;
      }

      try {
        const response = await fetch("/api/pages/web-oauth/callback-submit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ state, access_token: token, error })
        });
        const data = await response.json();
        if (response.ok && data.success && data.status === "QUEUED") {
          icon.className = "icon-wrapper icon-success";
          icon.innerHTML = "&#10004;";
          title.innerText = "Đã nhận kết quả Facebook";
          msg.innerText = "Ứng dụng đang đồng bộ Page. Bạn có thể mở ứng dụng để theo dõi hoặc đóng cửa sổ này.";
          successActions.style.display = "flex";
          fallbackNote.style.display = "block";
        } else if (response.ok && data.status === "FAILED") {
          throw new Error("Facebook authorization was declined or sync failed. The existing connection was kept.");
        } else if (response.ok && data.success && data.status === "SUCCEEDED") {
          icon.className = "icon-wrapper icon-success";
          icon.innerHTML = "&#10004;";
          title.innerText = "Đồng bộ Page thành công";
          msg.innerText = "Bạn có thể mở ứng dụng để tiếp tục hoặc đóng cửa sổ này.";
          successActions.style.display = "flex";
          fallbackNote.style.display = "block";
        } else {
          throw new Error(data.detail || data.message || "Xác thực không thành công.");
        }
      } catch (err) {
        icon.className = "icon-wrapper icon-error";
        icon.innerHTML = "&#10006;";
        title.innerText = "Lỗi kết nối";
        msg.innerText = "Không thể hoàn tất kết nối Facebook. Hãy quay lại ứng dụng, mở mục Quản lý Page và bấm Kết nối Facebook để thử lại.";
        closeAction.style.display = "flex";
      }
    })();
  </script>
</body>
</html>
"""


@router.get("/oauth/meta/callback", response_class=HTMLResponse)
def oauth_meta_callback_page(request: Request):
    """
    Điểm tiếp nhận chuyển hướng từ Facebook.
    Phục vụ trang HTML xử lý token từ fragment và gửi về backend.
    Hỗ trợ xử lý trực tiếp nếu Facebook trả code qua query parameter.
    """
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    error = request.query_params.get("error") or request.query_params.get("error_description")

    # Nếu Facebook trả code trực tiếp trên query string (Authorization Code Grant):
    if code and state:
        try:
            app_id, secret = credentials()
            redirect = callback_url()
            token_resp = requests.get(
                f"https://graph.facebook.com/{GRAPH_API_VERSION}/oauth/access_token",
                params={
                    "client_id": app_id,
                    "redirect_uri": redirect,
                    "client_secret": secret,
                    "code": code,
                },
                timeout=15,
            )
            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                raise ValueError(token_data.get("error", {}).get("message") or "Không lấy được access_token từ code.")
            meta_web.complete_by_state(state, access_token, auto_confirm=True)
            # Render trang thành công trực tiếp
            return _callback_response(CALLBACK_HTML_TEMPLATE.replace(
                "Đang xác thực tài khoản…", "Kết nối thành công!"
            ).replace(
                "icon-loading", "icon-success"
            ).replace(
                "Vui lòng chờ trong giây lát, hệ thống đang đồng bộ kết nối với phần mềm.",
                "Đã xác thực và đồng bộ với phần mềm. Bạn có thể đóng tab này lại."
            ))
        except Exception as exc:
            return _callback_response(CALLBACK_HTML_TEMPLATE.replace(
                "Đang xác thực tài khoản…", "Lỗi kết nối"
            ).replace(
                "icon-loading", "icon-error"
            ).replace(
                "Vui lòng chờ trong giây lát, hệ thống đang đồng bộ kết nối với phần mềm.",
                "Không thể hoàn tất kết nối Facebook. Hãy quay lại ứng dụng, mở mục Quản lý Page và bấm Kết nối Facebook để thử lại."
            ))

    return _callback_response(CALLBACK_HTML_TEMPLATE)


@router.post("/api/pages/web-oauth/callback-submit")
def oauth_meta_callback_submit(body: CallbackSubmitBody):
    """
    Endpoint nội bộ nhận state và access_token từ trang callback HTML để hoàn tất OAuth.
    Công khai, không yêu cầu Authorization header vì state đã chứa chữ ký ngẫu nhiên an toàn.
    """
    try:
        result = meta_web.complete_by_state(
            state=body.state,
            token=body.access_token,
            error=body.error,
            auto_confirm=True,
        )
        return {
            "success": True,
            "job_id": result["job_id"],
            "status": result["status"],
            "message": "Đã ghi nhận kết nối Facebook.",
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
