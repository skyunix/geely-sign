#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
极氪汽车青龙面板脚本（Python 版）
功能：版本查询、每日签到、领碎片、领步行碳积分、领极值能量球

Token 获取：抓包 api-gw-toc.zeekrlife.com 域名下任意请求的 Authorization 头
环境变量：zeekr_ck，直接填抓包的 Bearer eyxxxx
DEBUG 日志可用 --debug 参数
青龙命令：task zeekr.py
"""

import base64
import hashlib
import json
import logging
import os
import random
import sys
import time
from datetime import datetime

import requests

try:
    from notify import send
except ImportError:
    send = None


LOG_LEVEL = "DEBUG" if "--debug" in sys.argv[1:] else "INFO"
logging.basicConfig(level=getattr(logging, LOG_LEVEL), format="%(message)s")
logger = logging.getLogger("zeekr")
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

# 青龙环境变量名（存储抓包 Authorization）
ENV_KEY = "zeekr_ck"

# 生产环境签名密钥及网关配置
SIGN_SECRET = "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCz09z6e9WOcNq+nUMX8Vq1Xe2EmJxuR3XbturefioF)E(Fl"
APP_ID = "ONEX97FB91F061405"
BASE_URL = "https://api-gw-toc.zeekrlife.com"

# 业务接口
# 版本查询接口，appType=1 为 iOS，2 为安卓
API_APP_VERSION = "/zeekrlife-app-user/v1/pub/appVersion?appSource=1&appType=1"
API_SIGN_IN = "/zeekrlife-mp-val/toc/v1/zgreen/center"
API_UNCOLLECTED = "/zeekrlife-mp-val/v1/carEnergy/getUncollectedBallsPageNew"
API_CLAIM_DEBRIS = "/zeekrlife-mp-mkt/toc/v1/apply/batchApply"
API_CLAIM_WALK = "/zeekrlife-mp-val/v1/carEnergy/collectedAllEnergy"
API_CLAIM_INTEGRAL = "/zeekrlife-mp-val/v1/carEnergy/collectIntegralZeekrBalls"

# 可领取奖励类型（以接口返回的 valDefineCode 区分）
VAL_DEFINE_DEBRIS = "DEBRIS"          # 碎片
VAL_DEFINE_WALK = "CARBON_VALUE"      # 步行碳积分
VAL_DEFINE_INTEGRAL = "ZEEKR_VALUE"   # 极值能量球

# App 默认版本号
DEFAULT_APP_VERSION = "5.0.0"

# 默认灰度码
DEFAULT_GRAY_CODE = "gray144"


def get_formatted_timestamp():
    """格式化当前时间，形如 03/08/2026/12:34"""
    return datetime.now().strftime("%d/%m/%Y/%H:%M")


def get_random_string(n=15):
    """生成随机字符串"""
    chars = "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz1234567890"
    return "".join(random.choice(chars) for _ in range(n))


def calculate_sign(timestamp, nonce):
    """计算 x_ca_sign：[密钥, nonce, timestamp] 字符串排序拼接后 SHA1"""
    raw = "".join(sorted([SIGN_SECRET, nonce, timestamp], key=str))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def parse_jwt(token):
    """解析 JWT，提取 accountId、deviceId、过期时间
    """
    try:
        payload_b64 = token.replace("Bearer ", "").split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
    except (IndexError, ValueError) as exc:
        logger.debug("JWT payload 解析失败: %s", exc)
        return None, None, 0, 0
    exp_ts = payload.get("exp", 0)
    days_left = int((exp_ts - time.time()) // 86400)
    # sub 结构解析失败不影响有效期判断，仅降级为无法获取 accountId
    try:
        sub = json.loads(payload["sub"])
        account_id = str(sub["accountInfoDTO"]["accountId"])
        device_id = (sub.get("accountLoginInfoDTO") or {}).get("lastLoginDeviceId")
    except (KeyError, ValueError, TypeError) as exc:
        logger.debug("JWT sub 解析失败: %s", exc)
        account_id, device_id = None, None
    return account_id, device_id, exp_ts, days_left


def rand_sleep(min_s, max_s):
    """随机等待，模拟真实用户操作节奏"""
    delay = random.uniform(min_s, max_s)
    logger.debug("等待 %.1fs ...", delay)
    time.sleep(delay)


class Zeekr:
    """极氪汽车签到与奖励领取"""

    def __init__(self, authorization):
        self.authorization = authorization
        self.account_id, self.device_id, exp_ts, self.days_left = parse_jwt(authorization)
        self.token_valid = exp_ts > 0
        self.app_version = DEFAULT_APP_VERSION
        self.gray_code = DEFAULT_GRAY_CODE
        self.session = requests.Session()

    def _get_headers(self):
        """构建 H5 通道请求头，包含签名"""
        timestamp = str(int(time.time() * 1000))
        nonce = get_random_string(15)
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh-Hans;q=0.9",
            "Authorization": self.authorization,
            "x_ca_key": "H5-SIGN-SECRET-KEY",
            "x_ca_nonce": nonce,
            "x_ca_timestamp": timestamp,
            "x_ca_sign": calculate_sign(timestamp, nonce),
            "WorkspaceId": "prod",
            "Version": "2",
            "app_type": "h5",
            "app_code": "toc_h5_green_zeekrapp",
            "platform": "",
            "platform_h5": "IOS",
            "risk_platform": "h5",
            "riskTimeStamp": timestamp,
            "riskVersion": "1",
            "device_id": self.device_id or "",
            "x_gray_code": self.gray_code,
            "AppId": APP_ID,
            f"X-CORS-{APP_ID}-prod": "1",
            "Eagleeye-Sessionid": "",
            "Eagleeye-Traceid": "",
            "Origin": "https://activity-h5.zeekrlife.com",
            "Referer": "https://activity-h5.zeekrlife.com/",
            "User-Agent": (
                "Mozilla/5.0 (iPhone; CPU iPhone OS 18_8 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) "
                f"zeekr_iOS_v{self.app_version}"
            ),
        }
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

    def _post(self, path, body):
        """POST 业务接口的快捷封装"""
        return self._request("POST", f"{BASE_URL}{path}", self._get_headers(),
                             json.dumps(body, separators=(",", ":")))

    def check_version(self):
        """查询 App 最新版本号（iOS）与灰度码，用于请求头"""
        result = self._request("GET", f"{BASE_URL}{API_APP_VERSION}", self._get_headers())
        version = None
        if result and result.get("code") == "000000":
            data = result.get("data") or {}
            version = (data.get("appVersion") or data.get("version")
                       or data.get("versionName"))
            if data.get("grayCode"):
                self.gray_code = data["grayCode"]
        if version:
            self.app_version = version
            logger.info("🆕 %s 最新版本号: %s（灰度码: %s）",
                        get_formatted_timestamp(), version, self.gray_code)
            return True
        logger.info("⚠️ %s 版本号查询失败，使用默认版本: %s",
                    get_formatted_timestamp(), self.app_version)
        return False

    def sign(self):
        """签到（领取绿色能量）"""
        result = self._post(API_SIGN_IN, {})
        if not result:
            return False
        if result.get("code") == "000000":
            data = result.get("data") or {}
            sign_list = data.get("signInZgreenInfo") or []
            task_name = sign_list[1].get("taskName") if len(sign_list) > 1 else None
            if data.get("first"):
                logger.info("✅ %s 签到成功: %s", get_formatted_timestamp(), task_name)
            else:
                logger.info("✅ %s 今日已签到: %s", get_formatted_timestamp(), task_name)
            return True
        logger.info("❌ %s 签到失败: %s", get_formatted_timestamp(), result.get("msg"))
        return False

    def get_uncollected(self):
        """查询可领取奖励列表，按类型分组返回"""
        if not self.account_id:
            logger.info("⚠️ %s 未能从Token解析出accountId，跳过奖励领取",
                        get_formatted_timestamp())
            return None
        result = self._post(API_UNCOLLECTED, {"accountId": self.account_id})
        if not (result and result.get("code") == "000000"):
            logger.info("❌ %s 查询可领取奖励失败", get_formatted_timestamp())
            return None
        items = (result.get("data") or {}).get("uncollectedVal") or []
        debris = [i for i in items if i.get("valDefineCode") == VAL_DEFINE_DEBRIS]
        walk = [i for i in items if i.get("valDefineCode") == VAL_DEFINE_WALK]
        integral = [i for i in items if i.get("valDefineCode") == VAL_DEFINE_INTEGRAL]
        logger.info("📦 %s 可领取: %d 个碎片, %d 个步行奖励, %d 个极值",
                    get_formatted_timestamp(), len(debris), len(walk), len(integral))
        return debris, walk, integral

    def claim_debris(self, debris_list):
        """领取碎片，逐个请求"""
        results = []
        for idx, item in enumerate(debris_list):
            if idx > 0:
                rand_sleep(1, 2)
            body = {"applyCmdList": [{
                "record": item.get("eventCode"),
                "payContent": {"bubbleAssetsId": item.get("id")},
                "applyExt": {"origin": item.get("sourceId")},
            }]}
            result = self._post(API_CLAIM_DEBRIS, body)
            if result and result.get("code") == "000000" and isinstance(result.get("data"), list):
                for record in result["data"]:
                    if record.get("success"):
                        snapshot = (record.get("invoice") or {}).get("materialSnapshot") or {}
                        name = snapshot.get("name") or "未知"
                        fragment = (snapshot.get("medalTemplateSnapshot") or {}).get("name") or "碎片"
                        results.append(f"{name}({fragment})")
            else:
                logger.info("❌ %s 领取碎片失败 [%d/%d]: %s", get_formatted_timestamp(),
                            idx + 1, len(debris_list), (result or {}).get("msg"))
        if results:
            logger.info("🧩 %s 碎片奖励: %s", get_formatted_timestamp(), ", ".join(results))
        return results

    def _claim_energy(self, api, items, label, emoji, unit):
        """逐个领取能量球类奖励（步行碳积分 / 极值能量球），返回累计值"""
        total = 0
        for idx, item in enumerate(items):
            if idx > 0:
                rand_sleep(1, 2)
            result = self._post(api, {"energyIds": [item.get("id")]})
            if result and result.get("code") == "000000":
                total += item.get("val") or 0
            else:
                logger.info("❌ %s 领取%s失败 [%d/%d]: %s", get_formatted_timestamp(),
                            label, idx + 1, len(items), (result or {}).get("msg"))
        if total:
            logger.info("%s %s %s: +%d%s", emoji, get_formatted_timestamp(),
                        label, total, f" {unit}" if unit else "")
        return total

    def claim_walk(self, walk_list):
        """领取步行碳积分"""
        return self._claim_energy(API_CLAIM_WALK, walk_list, "步行奖励", "🚶", "碳积分")

    def claim_integral(self, integral_list):
        """领取极值能量球"""
        return self._claim_energy(API_CLAIM_INTEGRAL, integral_list, "极值能量球", "⚡", "")

    def claim_rewards(self):
        """签到后领取全部可领奖励：碎片 → 步行 → 极值"""
        rand_sleep(4, 5)
        groups = self.get_uncollected()
        if not groups:
            return
        debris, walk, integral = groups
        if not (debris or walk or integral):
            logger.info("📦 %s 暂无可领取奖励", get_formatted_timestamp())
            return
        if debris:
            self.claim_debris(debris)
            rand_sleep(2, 3)
        if walk:
            self.claim_walk(walk)
            rand_sleep(2, 3)
        if integral:
            self.claim_integral(integral)


def push_notify():
    """调用青龙 notify 模块推送本次运行日志，非青龙环境自动跳过"""
    if send is None or not NOTIFY_CONTENT:
        return
    try:
        send("极氪汽车签到", "\n".join(NOTIFY_CONTENT))
    except Exception as exc:
        logger.debug("通知推送失败: %s", exc)


def main():
    token = os.environ.get(ENV_KEY, "").strip()
    if not token:
        logger.info("❌ 未找到环境变量 %s", ENV_KEY)
        logger.info('   格式：直接填抓包的 Authorization，如 Bearer eyxxxx')
        push_notify()
        sys.exit(1)

    zeekr = Zeekr(token)
    if zeekr.account_id:
        logger.info("👤 %s 账号: %s", get_formatted_timestamp(), zeekr.account_id)
    if not zeekr.token_valid:
        logger.info("❌ %s Token无法解析（格式错误或已过期），请重新抓包获取！",
                    get_formatted_timestamp())
        push_notify()
        sys.exit(1)
    if zeekr.days_left <= 0:
        logger.info("❌ %s Token已过期，请重新抓包获取！", get_formatted_timestamp())
        push_notify()
        sys.exit(1)
    if zeekr.days_left < 7:
        logger.info("⚠️ %s Token即将过期（剩余 %d 天），请尽快更新！",
                    get_formatted_timestamp(), zeekr.days_left)
    else:
        logger.info("🔑 %s Token剩余 %d 天", get_formatted_timestamp(), zeekr.days_left)

    zeekr.check_version()
    if zeekr.sign():
        zeekr.claim_rewards()

    push_notify()


if __name__ == "__main__":
    main()
