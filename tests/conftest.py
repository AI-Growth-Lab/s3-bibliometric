"""The usage counter stays off in the tests, whatever this computer's user has answered."""
import os

os.environ["S3BIB_COUNT_USAGE"] = "0"
