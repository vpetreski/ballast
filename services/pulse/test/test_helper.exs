{:ok, _apps} = Application.ensure_all_started([:telemetry, :stream_data, :plug, :bandit])
Application.put_env(:pulse, :keys_file, Pulse.Witness.keys_file(50))
ExUnit.start(exclude: [:integration], capture_log: true)
Logger.configure(level: :warning)
