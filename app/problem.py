"""Something went wrong in a way the user can understand and fix."""


class Problem(Exception):
    def __init__(self, title, fix=""):
        super().__init__(title)
        self.title, self.fix = title, fix
