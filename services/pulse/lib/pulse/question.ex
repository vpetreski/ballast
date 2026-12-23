defmodule Pulse.Question do
  @moduledoc """
  A question about the past, in a closed vocabulary, whose answer never changes.

  Only time that is over may be asked about, and a stored second is never written again. So the same question always gives
  the same rows and the same hash, and a person or a program that cites the hash can be checked. `query_id` *is* the
  question: a path to ask again.
  """

  alias Pulse.Store

  @metrics %{
    "frequency_median_uhz" => {:frequency_median_uhz, :median},
    "frequency_min_uhz" => {:frequency_min_uhz, :min},
    "frequency_max_uhz" => {:frequency_max_uhz, :max},
    "homes_power_w" => {:homes_power_w, :median},
    "reporting" => {:reporting, :median}
  }
  @steps [1, 10, 60]
  @most_rows 3_600
  @names ~w(scope metric from_us to_us step)

  @enforce_keys [:scope, :metric, :from_us, :to_us, :step]
  defstruct @enforce_keys

  @type t :: %__MODULE__{
          scope: String.t(),
          metric: String.t(),
          from_us: non_neg_integer,
          to_us: pos_integer,
          step: pos_integer
        }

  @doc "Reads the parameters of a request about these districts, or says what is wrong with them."
  @spec parse(%{String.t() => term}, [String.t(), ...]) :: {:ok, t} | {:error, String.t()}
  def parse(params, districts) do
    with [] <- Map.keys(params) -- @names,
         [] <- @names -- Map.keys(params),
         %{"scope" => scope, "metric" => metric} = params,
         :ok <- check(scope in ["grid" | districts], "scope is grid, or #{hd(districts)} to #{List.last(districts)}"),
         :ok <- check(is_map_key(@metrics, metric), "metric is one of #{Enum.join(Map.keys(@metrics), ", ")}"),
         {:ok, step} <- whole(params["step"]),
         :ok <- check(step in @steps, "step is 1, 10 or 60 seconds"),
         {:ok, from_us} <- whole(params["from_us"]),
         {:ok, to_us} <- whole(params["to_us"]),
         :ok <-
           check(rem(from_us, step * 1_000_000) == 0 and rem(to_us, step * 1_000_000) == 0, "times are whole steps"),
         :ok <- check(from_us < to_us, "from_us is before to_us"),
         :ok <- check(div(to_us - from_us, step * 1_000_000) <= @most_rows, "at most #{@most_rows} steps at once") do
      {:ok, %__MODULE__{scope: scope, metric: metric, from_us: from_us, to_us: to_us, step: step}}
    else
      [name | _] -> {:error, "exactly these parameters: #{Enum.join(@names, ", ")}; look at #{name}"}
      {:error, reason} -> {:error, reason}
    end
  end

  @doc "The answer, or why there is none: too early, or too late."
  @spec answer(t) :: {:ok, map} | {:not_yet, integer} | {:gone, integer}
  def answer(%__MODULE__{} = question) do
    {from_us, until_us} = Store.closed_span()

    cond do
      question.to_us > until_us ->
        {:not_yet, until_us}

      question.from_us < from_us ->
        {:gone, from_us}

      true ->
        rows =
          Store.history(
            question.scope,
            Map.fetch!(@metrics, question.metric),
            question.from_us,
            question.to_us,
            question.step * 1_000_000
          )

        {:ok,
         %{
           query_id: id(question),
           rows: Enum.map(rows, &Tuple.to_list/1),
           result_sha256: fingerprint(id(question), rows)
         }}
    end
  end

  @spec id(t) :: String.t()
  def id(q) do
    "/v1/telemetry/query?scope=#{q.scope}&metric=#{q.metric}&from_us=#{q.from_us}&to_us=#{q.to_us}&step=#{q.step}"
  end

  @doc "SHA-256 over the question and one line `at_us:value` per row, every line ending in a line feed."
  @spec fingerprint(String.t(), [{integer, integer}]) :: String.t()
  def fingerprint(id, rows) do
    lines = [id, ?\n | Enum.map(rows, fn {at_us, value} -> "#{at_us}:#{value}\n" end)]
    :crypto.hash(:sha256, lines) |> Base.encode16(case: :lower)
  end

  # Only the canonical way to write a number, so that one question has one name. It must also fit PostgreSQL's bigint.
  defp whole(text) do
    if is_binary(text) and text =~ ~r/\A(0|[1-9]\d{0,17})\z/,
      do: {:ok, String.to_integer(text)},
      else: {:error, "step, from_us and to_us are whole numbers"}
  end

  defp check(true, _reason), do: :ok
  defp check(false, reason), do: {:error, reason}
end
