from collections import UserDict

class CustomDefaultDict(UserDict):
    def __init__(self, default_value):
        self.default_value = default_value
        super().__init__()

    def __getitem__(self, key):
        try:
            return self.data[key]
        except KeyError:
            self.__setitem__(key, self.default_value)
            return self.default_value