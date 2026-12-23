defmodule Pulse.QuestionTest do
  use ExUnit.Case, async: true

  alias Pulse.{Island, Question}

  @good %{
    "scope" => "grid",
    "metric" => "frequency_min_uhz",
    "from_us" => "0",
    "to_us" => "60000000",
    "step" => "10"
  }

  defp parse(params), do: Question.parse(params, Island.scenario().districts)

  test "the id is the question, always written the same way" do
    assert {:ok, question} = parse(@good)

    assert Question.id(question) ==
             "/v1/telemetry/query?scope=grid&metric=frequency_min_uhz&from_us=0&to_us=60000000&step=10"
  end

  test "the fingerprint is the one that the README shows how to compute" do
    # printf '%s\n' '/v1/telemetry/query?q' 0:50000000 10000000:49412000 | sha256sum
    assert Question.fingerprint("/v1/telemetry/query?q", [{0, 50_000_000}, {10_000_000, 49_412_000}]) ==
             "cd97da586647e76783346d04edc1cc09d6e04404fe381bc8579e5c2c446ea1b8"
  end

  test "refuses what is outside the vocabulary" do
    for {name, bad} <- [
          {"scope", "grid; drop table seconds"},
          {"scope", "district-7"},
          {"scope", "district-20"},
          {"scope", ["grid"]},
          {"metric", "password"},
          {"step", "7"},
          {"step", "010"},
          {"from_us", "-10000000"},
          {"from_us", "5"},
          {"from_us", "60000000"},
          {"to_us", "99999999999999999999"},
          {"to_us", "9000000000000000"},
          {"extra", "1"}
        ] do
      assert {:error, reason} = @good |> Map.put(name, bad) |> parse()
      assert is_binary(reason)
    end

    assert {:error, _} = @good |> Map.delete("step") |> parse()
  end
end
