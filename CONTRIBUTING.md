# Contributing to Surf Accounting

Thank you for your interest in contributing to Surf Accounting! We welcome contributions from everyone.

## Code of Conduct

By participating in this project, you agree to abide by our code of conduct.

## How to Contribute

### Reporting Bugs

- Use the GitHub Issue Tracker to report bugs.
- Provide a clear and descriptive title.
- Include steps to reproduce the issue.
- Describe the expected vs. actual behavior.

### Suggesting Enhancements

- Open a new issue with the "feature request" template.
- Explain why the enhancement would be useful.
- Check the README's [Scope](README.md#scope) section first. The product's
  deliberate limits are listed there — notably that one installation serves one
  organisation — and a proposal that removes one of them is a proposal for a
  different product, so please open it as a discussion rather than a pull
  request.

### Pull Requests

1. Fork the repository.
2. Create a new branch for your feature or bug fix: `git checkout -b feature/your-feature-name`.
3. Make your changes and ensure they follow the project's code style.
4. Run tests to ensure no regressions:
   - Backend: `pytest`
   - Frontend: `npm test`
   - Frontend lint: `npm run lint`
   - If you changed a route, its docstring or a permission: regenerate the API
     reference with `python3 scripts/api_docs.py` and commit the result. CI runs
     `python3 scripts/api_docs.py --check`, which fails when
     [docs/API.md](docs/API.md) or [docs/openapi.json](docs/openapi.json) no longer
     matches the routes.
5. Commit your changes: `git commit -m 'Add some feature'`.
6. Push to your branch: `git push origin feature/your-feature-name`.
7. Submit a pull request to the `main` branch.

## Development Setup

Please refer to the [README.md](README.md) for instructions on setting up your development environment.

## Style Guides

- **Python**: Follow PEP 8 and use `ruff` or `black` for formatting.
- **JavaScript/Vue**: Follow standard Vue guidelines and use `prettier` for formatting.
