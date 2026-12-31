# syntax=docker/dockerfile:1
# Built from the repository root, because the contracts live there: docker build -f services/members/Dockerfile .
FROM ruby:4.0.10-slim-trixie AS base
WORKDIR /app
ENV BUNDLE_DEPLOYMENT=1 BUNDLE_PATH=/gems BUNDLE_WITHOUT=check MALLOC_ARENA_MAX=2

FROM base AS compiler
RUN apt-get update && apt-get install --yes --no-install-recommends build-essential && rm -r /var/lib/apt/lists
COPY services/members/Gemfile services/members/Gemfile.lock ./
RUN bundle install --jobs 4 && rm -r /gems/ruby/4.0.0/cache

# Everything the tests need. The source is mounted, see ./check.
FROM compiler AS check
ENV BUNDLE_WITHOUT="" RUBYLIB=/ballast/contracts/gen/ruby
RUN bundle install --jobs 4
WORKDIR /ballast/services/members

FROM base
# Ruby brings a debugger that nobody starts here, and its version has CVE-2026-162279 and CVE-2026-162280.
RUN gem uninstall --install-dir "$(ruby -e 'puts Gem.default_dir')" --executables debug
COPY --from=compiler /gems /gems
COPY contracts/gen/ruby contracts
COPY services/members/Gemfile services/members/Gemfile.lock ./
COPY services/members/bin bin
COPY services/members/db db
COPY services/members/lib lib
COPY services/members/public public
COPY services/members/views views
ENV RUBYLIB=/app/contracts
USER 65532:65532
EXPOSE 7490
ENTRYPOINT ["bundle", "exec", "bin/members"]
