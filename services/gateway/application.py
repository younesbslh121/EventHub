from services.gateway.ports import IdentityProvider


class Identity:
    def __init__(self, provider: IdentityProvider):
        self.provider = provider

    def login(self, email, password):
        return self.provider.login(email, password)

    def register(self, email, password, name):
        return self.provider.register(email, password, name)
