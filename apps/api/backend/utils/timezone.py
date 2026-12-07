import zoneinfo

from datetime import UTC, date, datetime
from typing import Final

from backend.core.conf import settings

# 基于 wikipedia：https://en.wikipedia.org/wiki/List_of_tz_database_time_zones#List
_UTC_IDENTIFIERS: Final = frozenset({
    'Etc/UCT',
    'Etc/Universal',
    'Etc/UTC',
    'Etc/Zulu',
    'UCT',
    'Universal',
    'UTC',
    'Zulu',
})


class TimeZone:
    def __init__(self) -> None:
        """初始化时区转换器"""
        if settings.DATETIME_TIMEZONE in _UTC_IDENTIFIERS:
            self.tz_info = UTC
        else:
            self.tz_info = zoneinfo.ZoneInfo(settings.DATETIME_TIMEZONE)

    def now(self) -> datetime:
        """获取当前时区时间"""
        return datetime.now(self.tz_info)

    def from_datetime(self, t: datetime) -> datetime:
        """
        将 datetime 对象转换为当前时区时间

        :param t: 需要转换的 datetime 对象
        :return:
        """
        return t.astimezone(self.tz_info)

    def from_str(self, t_str: str, format_str: str = settings.DATETIME_FORMAT) -> datetime:
        """
        将时间字符串转换为当前时区的 datetime 对象

        :param t_str: 时间字符串
        :param format_str: 时间格式字符串，默认为 settings.DATETIME_FORMAT
        :return:
        """
        return datetime.strptime(t_str, format_str).replace(tzinfo=self.tz_info)

    @staticmethod
    def to_str(t: datetime, format_str: str = settings.DATETIME_FORMAT) -> str:
        """
        将 datetime 对象转换为指定格式的时间字符串

        ⚠️ 输出**不带时区标记**，所以只能用在「不出网」的地方：日志前缀、
        写完自己再读回来的 Redis 值（配 `from_str` 成对使用）。
        要下发给前端的一律用 `to_iso()` —— 不带时区标记的时间到了浏览器
        就只能靠猜，猜错了不报错，只是整体偏几小时。

        :param t: datetime 对象
        :param format_str: 时间格式字符串，默认为 settings.DATETIME_FORMAT
        :return:
        """
        return t.strftime(format_str)

    @staticmethod
    def to_iso(t: datetime) -> str:
        """
        转成 ISO 8601（带时区偏移，如 `2026-08-22T11:59:47+08:00`）。

        给**绕过了 pydantic 序列化器、自己拼字符串**的那几处用（token 里的
        `last_login_time`、监控页的 `startup`）。走 schema 的字段不用管，
        pydantic 默认就是这个格式（`SchemaBase` 刻意不再自定义 encoder）。

        :param t: datetime 对象（必须是 aware 的，否则下发的还是没有时区标记）
        :return:
        """
        return t.isoformat()

    def today_in(self, tz_name: str | None) -> date:
        """
        某个时区里「今天」是哪天 —— 给要按**用户**的日历算日期的地方用（AI 帮填里的「明天 / 下周一」）。

        🔴 不能用 `self.now().date()`：那是**服务端**时区的今天。服务端在上海、用户在洛杉矶时，
        洛杉矶周一下午上海已经是周二，「明天」就被算成了周三（时区体检 2026-12-07）。
        名字为空或 zoneinfo 不认识时回落服务端时区（`sys_user.timezone` 写入时校验过，回落只是兜底）。

        :param tz_name: IANA 时区标识，通常是 `request.user.timezone`
        :return:
        """
        try:
            zone = zoneinfo.ZoneInfo(tz_name) if tz_name else self.tz_info
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            zone = self.tz_info
        return self.now().astimezone(zone).date()

    @staticmethod
    def to_utc(t: datetime | int) -> datetime:
        """
        将 datetime 对象或时间戳转换为 UTC 时区时间

        :param t: 需要转换的 datetime 对象或时间戳
        :return:
        """
        if isinstance(t, datetime):
            return t.astimezone(UTC)
        return datetime.fromtimestamp(t, tz=UTC)


timezone: TimeZone = TimeZone()
