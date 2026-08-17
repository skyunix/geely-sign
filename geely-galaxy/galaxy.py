#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
吉利银河青龙面板脚本（Python 版）
功能：版本校验、签到、签到盲盒进度提示、查询星积分

使用说明见 README.md
环境变量：galaxy_ck（refreshToken值&deviceSN值）；DEBUG 日志可用 --debug 参数
命令：all（默认，签到+奖品记录）/ sign（仅签到）/ prizes（仅奖品记录）
青龙命令：task galaxy.py
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timezone

import requests

try:
    from notify import send
except ImportError:
    send = None


LOG_LEVEL = "DEBUG" if "--debug" in sys.argv[1:] else "INFO"
logging.basicConfig(level=getattr(logging, LOG_LEVEL), format="%(message)s")
logger = logging.getLogger("galaxy")
# 屏蔽 urllib3 自身的连接日志，保持输出简洁
logging.getLogger("urllib3").setLevel(logging.WARNING)

# 收集 INFO 日志用于青龙通知推送
NOTIFY_CONTENT = []


class _NotifyHandler(logging.Handler):
    def emit(self, record):
        NOTIFY_CONTENT.append(record.getMessage())


_notify_handler = _NotifyHandler()
_notify_handler.setLevel(logging.INFO)
logger.addHandler(_notify_handler)

# 青龙环境变量名（存储 refreshToken&deviceSN）
ENV_KEY = "galaxy_ck"

# 域名及签名配置
HOST_APP = "https://galaxy-app.geely.com"
HOST_USER = "https://galaxy-user-api.geely.com"

# AppKey
APP_KEY = 204453306
USER_CENTER_KEY = 204179735

# AppKey 对应的 AppSecret
KEY_SECRETS = {
    APP_KEY: "uUwSi6m9m8Nx3Grx7dQghyxMpOXJKDGu",
    USER_CENTER_KEY: "UhmsX3xStU4vrGHGYtqEXahtkYuQncMf",
}

# 业务接口
# 版本查询接口，platformType=1 为 安卓，2 为 iOS
API_CHECK_VERSION = "/app/v1/version/checkVersion"
API_SIGN_BASE_DATA = "/app/v1/sign/getBaseData?isLoading=false"
API_LOGIN_REFRESH = "/api/v1/login/refresh"
API_USER_PRIZES = "/app/v1/sign/getUserPrizes"
API_POINTS_GET = "/h5/v1/points/get"
API_SIGN_STATE = "/app/v1/sign/state"
API_SIGN_ADD = "/app/v1/sign/add"

# App 默认版本号
APP_VERSION = "1.50.0"


def get_formatted_timestamp():
    """格式化当前时间，形如 03/08/2026/12:34"""
    return datetime.now().strftime("%d/%m/%Y/%H:%M")


DAYS_OF_WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def format_gmt_date():
    """生成 GMT 格式的 date 头，形如 Sun, 03 Aug 2026 12:34:56 GMT"""
    now = datetime.now(timezone.utc)
    return "{}, {:02d} {} {} {:02d}:{:02d}:{:02d} GMT".format(
        DAYS_OF_WEEK[now.weekday()], now.day, MONTHS[now.month - 1],
        now.year, now.hour, now.minute, now.second)


def calculate_content_md5(body):
    """计算请求体的 Content-MD5（Base64）"""
    digest = hashlib.md5(body.encode("utf-8")).digest()
    return base64.b64encode(digest).decode()


def calculate_signature(method, accept, content_md5, content_type,
                        date, key, nonce, timestamp, path):
    """按网关规则拼接待签名串并做 HMAC-SHA256 + Base64"""
    string_to_sign = (
        f"{method}\n"
        f"{accept}\n"
        f"{content_md5}\n"
        f"{content_type}\n"
        f"{date}\n"
        f"x-ca-key:{key}\n"
        f"x-ca-nonce:{nonce}\n"
        f"x-ca-timestamp:{timestamp}\n"
        f"{path}"
    )
    secret = KEY_SECRETS[key]
    digest = hmac.new(secret.encode("utf-8"),
                      string_to_sign.encode("utf-8"),
                      hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


class Galaxy:
    """吉利银河签到与星积分查询"""

    def __init__(self, refresh_token, device_sn):
        self.refresh_token_value = refresh_token
        self.device_sn = device_sn
        self.token = ""
        self.session = requests.Session()

    def _get_headers(self, key, path):
        """构建 GET 请求头"""
        date = format_gmt_date()
        timestamp = int(time.time() * 1000)
        nonce = str(uuid.uuid4())
        signature = calculate_signature(
            "GET", "application/json; charset=utf-8", "",
            "application/x-www-form-urlencoded; charset=utf-8",
            date, key, nonce, timestamp, path)
        headers = {
            "date": date,
            "x-ca-signature": signature,
            "x-ca-nonce": nonce,
            "x-ca-key": str(key),
            "ca_version": "1",
            "accept": "application/json; charset=utf-8",
            "usetoken": "1",
            "x-ca-timestamp": str(timestamp),
            "x-ca-signature-headers": "x-ca-nonce,x-ca-timestamp,x-ca-key",
            "x-refresh-token": "true",
            "content-type": "application/x-www-form-urlencoded; charset=utf-8",
            "user-agent": "ALIYUN-ANDROID-UA",
            "token": self.token,
            "deviceSN": self.device_sn,
            "txCookie": "",
            "appId": "galaxy-app",
            "appVersion": APP_VERSION,
            "platform": "Android",
            "Cache-Control": "no-cache",
            "Connection": "Keep-Alive",
            "Accept-Encoding": "gzip",
        }
        if key == USER_CENTER_KEY:
            # 用户中心域名
            headers["usetoken"] = "true"
            headers["host"] = "galaxy-user-api.geely.com"
            del headers["x-refresh-token"]
            headers["taenantid"] = "569001701001"
            headers["svcsid"] = ""
        else:
            # h5域名
            headers["host"] = "galaxy-app.geely.com"
        return headers

    def _post_headers(self, key, path, body):
        """构建 POST 请求头"""
        date = format_gmt_date()
        timestamp = int(time.time() * 1000)
        nonce = str(uuid.uuid4())
        content_md5 = calculate_content_md5(body)
        content_type = "application/json; charset=utf-8"
        signature = calculate_signature(
            "POST", "application/json; charset=utf-8", content_md5,
            content_type, date, key, nonce, timestamp, path)
        headers = {
            "date": date,
            "x-ca-signature": signature,
            "x-ca-appcode": "SWGeelyCode",
            "x-ca-nonce": nonce,
            "x-ca-key": str(key),
            "ca_version": "1",
            "accept": "application/json; charset=utf-8",
            "usetoken": "1",
            "content-md5": content_md5,
            "x-ca-timestamp": str(timestamp),
            "x-ca-signature-headers": "x-ca-nonce,x-ca-key,x-ca-timestamp",
            "x-refresh-token": "true",
            "user-agent": "ALIYUN-ANDROID-UA",
            "token": self.token,
            "deviceSN": self.device_sn,
            "txCookie": "",
            "appId": "galaxy-app",
            "appVersion": APP_VERSION,
            "platform": "Android",
            "Cache-Control": "no-cache",
            "sweet_security_info": '{"appVersion":"1.27.0","platform":"android"}',
            "methodtype": "6",
            "contenttype": "application/json",
            "Content-Type": content_type,
            "Connection": "Keep-Alive",
            "Accept-Encoding": "gzip",
        }
        headers["host"] = "galaxy-app.geely.com"
        return headers

    def _request(self, method, url, headers, body=None):
        """发起请求，DEBUG 时输出结构化请求/响应日志"""
        path = url.split(".com", 1)[-1] if ".com" in url else url
        start = time.time()
        try:
            resp = self.session.request(method, url, headers=headers,
                                        data=body, timeout=30)
        except requests.RequestException as exc:
            elapsed = int((time.time() - start) * 1000)
            logger.debug("%s %s | 请求异常 | %dms", method, path, elapsed)
            self._log_headers(headers, body)
            logger.debug("exception: %s", exc)
            logger.info("❌ %s 网络请求异常", get_formatted_timestamp())
            return None
        elapsed = int((time.time() - start) * 1000)
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug("%s %s | %d | %dms", method, path, resp.status_code, elapsed)
            if body:
                logger.debug("request body: %s", body)
            if resp.ok:
                logger.debug("response: %s | %s", resp.status_code, resp.text)
            else:
                self._log_headers(headers, body)
                logger.debug("response: %d | %s", resp.status_code, resp.text)
        try:
            return resp.json()
        except ValueError:
            return None

    @staticmethod
    def _log_headers(headers, body=None):
        """DEBUG 失败场景下结构化输出完整请求头"""
        width = max(len(k) for k in headers)
        for name, value in headers.items():
            logger.debug("  %-*s: %s", width, name, value)
        if body:
            logger.debug("  %-*s: %s", width, "body", body)

    def check_version(self):
        """版本校验：App 强制升级时自动更新全局版本号"""
        global APP_VERSION
        body = json.dumps(
            {"platformType": 1, "currentVersion": APP_VERSION},
            separators=(",", ":"))
        url = f"{HOST_APP}{API_CHECK_VERSION}"
        result = self._request("POST", url, self._post_headers(APP_KEY, API_CHECK_VERSION, body), body)
        if result and str(result.get("code")) == "0":
            data = result.get("data") or {}
            if data.get("haveNewVersion"):
                new_version = data.get("versionNo")
                if data.get("isForceUpdate") in (True, "true") and new_version:
                    logger.info("🆕 %s 发现新版本: %s（强制升级）", get_formatted_timestamp(), new_version)
                    APP_VERSION = new_version
                    logger.info("⚠️ %s 检测到强制升级，版本号已自动更新为: %s",
                                get_formatted_timestamp(), APP_VERSION)
                else:
                    logger.debug("🆕 %s 发现新版本: %s（非强制升级，无需更新版本号）",
                                 get_formatted_timestamp(), new_version)
            else:
                logger.info("✅ %s 版本校验: 当前版本 %s 已是最新",
                            get_formatted_timestamp(), APP_VERSION)
            return True
        logger.info("⚠️ %s 版本校验: 失败", get_formatted_timestamp())
        return False

    def get_base_data(self):
        """查询签到盲盒信息：连续签到天数、各盲盒剩余天数"""
        url = f"{HOST_APP}{API_SIGN_BASE_DATA}"
        result = self._request("GET", url, self._get_headers(APP_KEY, API_SIGN_BASE_DATA))
        if not (result and str(result.get("code")) == "0" and result.get("data")):
            logger.info("⚠️ %s 签到盲盒信息查询失败", get_formatted_timestamp())
            return False
        data = result["data"]
        continue_days = data.get("continueDays", 0)
        logger.info("📅 %s 已连续签到 %s 天", get_formatted_timestamp(), continue_days)
        for box in data.get("boxVos") or []:
            title = box.get("title") or f"{box.get('days')}天签到盲盒"
            remain = box.get("remainDay")
            open_state = box.get("mysteryBoxOpenState")
            if open_state in (1, "1"):
                logger.info("🎁 %s: 已开启，奖励已领取", title)
            elif remain is None or remain <= 0:
                logger.info("🎁 %s: 已达成，待开启", title)
            else:
                logger.info("🎁 %s: 还剩下 %s 天开启", title, remain)
        return True

    def refresh_token(self):
        """刷新 Token"""
        path = f"{API_LOGIN_REFRESH}?refreshToken={self.refresh_token_value}"
        url = f"{HOST_USER}{path}"
        result = self._request("GET", url, self._get_headers(USER_CENTER_KEY, path))
        if result and result.get("code") == "success":
            token_dto = (result.get("data") or {}).get("centerTokenDto") or {}
            if token_dto.get("token"):
                self.token = token_dto["token"]
                logger.info("✅ %s Token刷新成功", get_formatted_timestamp())
                return True
        message = (result or {}).get("message", "未知错误")
        logger.info("❌ %s 账号CK失效（Token刷新失败: %s）", get_formatted_timestamp(), message)
        return False

    def get_user_prizes(self):
        """查询盲盒奖品记录"""
        url = f"{HOST_APP}{API_USER_PRIZES}"
        result = self._request("POST", url, self._post_headers(APP_KEY, API_USER_PRIZES, ""), "")
        if not (result and str(result.get("code")) == "0"):
            logger.info("❌ %s 奖品记录查询失败", get_formatted_timestamp())
            return False
        prizes = result.get("data") or []
        if not prizes:
            logger.info("📦 %s 暂时没有获得奖品", get_formatted_timestamp())
            return True
        logger.info("🏆 %s 奖品记录（共 %s 条）", get_formatted_timestamp(), len(prizes))
        for prize in prizes:
            name = prize.get("title") or prize.get("prizeName") or prize.get("name") or "未知奖品"
            content = prize.get("prizeContent") or ""
            got_time = prize.get("createTime") or prize.get("prizeTime") or ""
            logger.info("  ├ %s%s %s", name, f"（{content}）" if content else "", got_time)
        return True

    def points(self):
        """查询星积分"""
        url = f"{HOST_APP}{API_POINTS_GET}"
        result = self._request("GET", url, self._get_headers(APP_KEY, API_POINTS_GET))
        if result and str(result.get("code")) == "0":
            data = result.get("data") or {}
            if "availablePoints" in data:
                logger.info("💰 %s 星积分: %s",
                            get_formatted_timestamp(), data["availablePoints"])
                return True
        logger.info("❌ %s 星积分查询: 失败", get_formatted_timestamp())
        return False

    def sign_state(self):
        """查询今日签到状态，True 表示已签到"""
        url = f"{HOST_APP}{API_SIGN_STATE}"
        result = self._request("GET", url, self._get_headers(APP_KEY, API_SIGN_STATE))
        if result and str(result.get("code")) == "0":
            if result.get("data") in (True, "true"):
                logger.info("✅ %s 今日已经签到啦！", get_formatted_timestamp())
                return True
            return False
        logger.info("❌ %s 查询签到状态失败！", get_formatted_timestamp())
        return False

    def sign(self):
        """签到：先查状态，未签到则执行签到"""
        if self.sign_state():
            self.get_base_data()
            self.points()
            return
        body = json.dumps({"signType": 0}, separators=(",", ":"))
        url = f"{HOST_APP}{API_SIGN_ADD}"
        result = self._request("POST", url, self._post_headers(APP_KEY, API_SIGN_ADD, body), body)
        if result and str(result.get("code")) == "0":
            logger.info("✅ %s 签到成功！", get_formatted_timestamp())
        elif self.sign_state():
            pass
        else:
            logger.info("❌ %s 签到失败！", get_formatted_timestamp())
        self.get_base_data()
        self.points()


def push_notify():
    """调用青龙 notify 模块推送本次运行日志，非青龙环境自动跳过"""
    if send is None or not NOTIFY_CONTENT:
        return
    try:
        send("吉利银河签到", "\n".join(NOTIFY_CONTENT))
    except Exception as exc:
        logger.debug("通知推送失败: %s", exc)


def main():
    commands = {"all", "sign", "prizes"}
    args = [arg for arg in sys.argv[1:] if arg != "--debug"]
    command = args[0] if args else "all"
    if command not in commands:
        logger.info("❌ 未知命令: %s（可用: all / sign / prizes）", command)
        sys.exit(1)

    ck = os.environ.get(ENV_KEY, "").strip()
    if not ck or "&" not in ck:
        logger.info("❌ 未找到环境变量 %s，或格式不正确（格式：refreshToken值&deviceSN值）", ENV_KEY)
        logger.info("   获取方式详见 README.md")
        push_notify()
        sys.exit(1)

    refresh_token, device_sn = ck.split("&", 1)
    galaxy = Galaxy(refresh_token, device_sn)

    if not galaxy.refresh_token():
        push_notify()
        sys.exit(1)

    if command in ("all", "sign"):
        galaxy.check_version()
        galaxy.sign()
    if command in ("all", "prizes"):
        galaxy.get_user_prizes()

    push_notify()


if __name__ == "__main__":
    main()
