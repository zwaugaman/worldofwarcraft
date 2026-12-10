"""A zero-count admin request can mean one item, so emit positive deltas only."""
def refill_delta(current,declared):
    if type(current) is not int or type(declared) is not int or current<0 or declared<=0:
        raise ValueError('Invalid observed supply quantity')
    return declared-current if current<declared and current<max(3,declared//4) else 0
