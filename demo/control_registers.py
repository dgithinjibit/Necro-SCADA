WRITE_LIMITS = {
    100: (0, 65535),
    104: (250, 600),
    106: (1, 100),
    108: (300, 600),
    110: (1, 50),
}


def validate_operator_write(register, value):
    if isinstance(register, bool) or not isinstance(register, int):
        raise ValueError("register must be an integer")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("value must be an integer")
    limits = WRITE_LIMITS.get(register)
    if limits is None:
        raise ValueError(f"register {register} is not operator-writable")
    minimum, maximum = limits
    if not minimum <= value <= maximum:
        raise ValueError(
            f"value for register {register} must be between {minimum} and {maximum}"
        )
    return value
