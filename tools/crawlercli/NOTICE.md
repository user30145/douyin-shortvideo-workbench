# CrawlerCLI runtime

This directory installs `@rlwb/crawlercli` version `0.2.3` as an isolated,
project-local runtime. CrawlerCLI is distributed under the Apache License 2.0.

- Project: https://github.com/echoonlyecho/CrawlerCli
- Package: https://www.npmjs.com/package/@rlwb/crawlercli

The short-video workflow only invokes its read-only Douyin profile and
user-posts commands. The workflow's UI, API, database, and fallback collector
remain first-party code.

After install, `apply-local-patches.cjs` raises CrawlerCLI's per-response
capture limit from 1 MiB to 8 MiB. Current Douyin profile-list responses can
exceed 1 MiB; without this compatibility patch CrawlerCLI deliberately drops
the truncated JSON and returns DOM-only rows with incomplete metrics.
