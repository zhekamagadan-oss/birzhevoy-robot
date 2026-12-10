import unittest
from decimal import Decimal

from birzhevoy_robot.bcs_api import BcsClient


class Response:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class PortfolioSession:
    def __init__(self):
        self.headers = {}
        self.requests = []

    def post(self, url, data=None, timeout=None):
        return Response({"access_token": "opaque", "expires_in": 3600})

    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        self.requests.append(url)
        if url.endswith("/portfolio"):
            return Response(
                [
                    {
                        "type": "moneyLimit",
                        "account": "A1",
                        "currencyCode": "RUB",
                        "exchange": "MOEX",
                        "quantity": {"type": "T1", "value": 1000},
                    },
                    {
                        "type": "moneyLimitAcquisition",
                        "account": "A1",
                        "currencyCode": "RUB",
                        "exchange": "MOEX",
                        "quantity": {"type": "T2", "value": 1000},
                    },
                    {
                        "type": "depoLimit",
                        "ticker": "SBER",
                        "quantity": 10,
                        "ratioQuantity": 10,
                        "currentPrice": 286.0,
                        "balancePrice": 280.0,
                        "currentValueRub": 2860.0,
                    },
                    {
                        "type": "depoLimitAcquisition",
                        "ticker": "SBER",
                        "quantity": 10,
                        "ratioQuantity": 10,
                        "currentPrice": 286.0,
                        "balancePrice": 280.0,
                        "currentValueRub": 2860.0,
                    },
                ]
            )
        if url.endswith("/limits"):
            return Response(
                {
                    "data": {
                        "moneyLimits": [
                            {"free": 800, "locked": 200, "currentBalance": 1000}
                        ]
                    }
                }
            )
        return Response({})

    def close(self):
        pass


class PortfolioParsingTests(unittest.TestCase):
    def test_money_and_duplicate_security_rows_are_not_double_counted(self):
        session = PortfolioSession()
        portfolio = BcsClient("refresh-token", session=session).portfolio()
        self.assertEqual(portfolio.cash_free, Decimal("800"))
        self.assertEqual(portfolio.cash_total, Decimal("1000"))
        self.assertEqual(portfolio.cash_blocked, Decimal("200"))
        self.assertEqual(len(portfolio.holdings), 1)
        self.assertEqual(portfolio.holdings[0].quantity, 10)
        self.assertEqual(portfolio.securities_value, Decimal("2860.0"))
        self.assertEqual(portfolio.total_value, Decimal("3860.0"))


if __name__ == "__main__":
    unittest.main()
