{:ok, _apps} = Application.ensure_all_started([:telemetry, :stream_data, :plug, :bandit])
ExUnit.start(exclude: [:integration], capture_log: true)
Logger.configure(level: :warning)
