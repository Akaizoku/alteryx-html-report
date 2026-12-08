"""HTML Report Python SDK v2 backend package."""

from setuptools import find_packages, setup

SUMMARY = (__doc__ or "").splitlines()[0]

setup(
    name="ayx_plugins",
    version="1.0.0",
    description=SUMMARY,
    packages=find_packages(exclude=["tests", "tests.*"]),
    include_package_data=True,
    python_requires=">=3.10",
)
