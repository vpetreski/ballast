defmodule Pulse.JsonLog do
  @moduledoc "One JSON object per line: `ts`, `level`, `service`, `msg`, and whatever else a map of our own holds."

  @spec format(:logger.log_event(), term) :: [iodata | byte, ...]
  def format(%{level: level, msg: msg, meta: meta}, _config) do
    base = %{ts: timestamp(meta.time), level: level, service: "pulse"}
    [JSON.encode_to_iodata!(Map.merge(base, body(msg, meta))), ?\n]
  end

  defp body({:report, %{msg: _} = fields}, _meta), do: fields

  defp body(msg, meta) do
    # Reports of the runtime know how to describe themselves. One line, however long the story.
    text = :logger_formatter.format(%{level: :info, msg: msg, meta: meta}, %{template: [:msg], single_line: true})
    %{msg: IO.chardata_to_string(text)}
  end

  defp timestamp(us), do: us |> DateTime.from_unix!(:microsecond) |> DateTime.to_iso8601()
end
