# Contributing to Pulse

Anyone can propose a fix, improvement, test or documentation change. The maintainer reviews pull requests and decides what gets merged. Read the [personal-use and contribution license](LICENSE) before submitting. Only submit work you have permission to share under those terms.

1. Fork this repository, create a branch and keep your change focused on one issue.
2. Follow the [build guide](README.md#build-from-a-fresh-checkout). For Windows run `python tests/native_check.py`. For Linux run `python -m unittest` in a graphical desktop with the dependencies installed.
3. Add a regression test when practical. Describe any manual checks, including the operating system, display scaling and relevant hardware.
4. Push the branch to your fork and open a pull request against `main`. Explain the behavior before and after, and flag any changes to networking, privileges, data collection or file deletion.

Keep generated packages, personal logs, credentials and local settings out of commits. Discuss dependency updates first and include the source, license and verification steps. Do not run untrusted builds with administrator privileges.

For a security concern, use **Security → Report a vulnerability** if enabled. Otherwise ask the maintainer for a private contact route without posting sensitive details.
