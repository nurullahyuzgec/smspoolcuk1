import requests

BASE_URL = "https://api.smspool.net"

class SMSPoolAPI:
    def __init__(self, api_key: str):
        self.api_key = api_key

    def _get(self, endpoint: str, params: dict = None) -> dict:
        if params is None:
            params = {}
        params["key"] = self.api_key
        try:
            r = requests.get(f"{BASE_URL}{endpoint}", params=params, timeout=15)
            return r.json()
        except Exception as e:
            return {"error": str(e)}

    def get_balance(self) -> dict:
        return self._get("/request/balance")

    def order_number(self, country: str = "Colombia", service: str = "any") -> dict:
        return self._get("/purchase/sms", {
            "country": country,
            "service": service,
            "pricing_option": 0
        })

    def check_sms(self, order_id: str) -> dict:
        return self._get("/sms/check", {"orderid": order_id})

    def cancel_order(self, order_id: str) -> dict:
        return self._get("/sms/cancel", {"orderid": order_id})
