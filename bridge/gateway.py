"""Read-only trade gate over the contract. If the RPC fails, fail closed by default: no trade, zero order size."""


class Gateway:
    def __init__(self, contract, fail_closed=True):
        self.c, self.fail_closed = contract, fail_closed

    def can_trade(self, agent: str) -> bool:
        try:
            return self.c.functions.canTrade(agent).call()
        except Exception:  # any failed read (RPC, wrong address, bad reply) is untrusted
            return not self.fail_closed

    def max_order_bps(self, agent: str) -> int:
        try:
            return self.c.functions.maxOrderBps(agent).call()
        except Exception:  # any failed read (RPC, wrong address, bad reply) is untrusted
            return 0 if self.fail_closed else 10000
