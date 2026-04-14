class CrawlerError(Exception):
    pass


class AuthExpired(CrawlerError):
    pass


class OtpRequired(CrawlerError):
    pass


class RateLimited(CrawlerError):
    pass


class SwiggyShapeError(CrawlerError):
    pass


class LoginFailed(CrawlerError):
    pass


class SessionNotFound(CrawlerError):
    pass
