package io.vanja.ballast.ledger.domain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

class ManifestTest {
  @Test
  void theHashIsTheOneEveryServiceComputes() throws Exception {
    JsonNode vector =
        new JsonMapper()
            .readTree(
                Files.readString(
                    Path.of(
                        System.getProperty("ballast.root"), "conformance/vectors/manifest.json")));
    List<Delivery> deliveries = new ArrayList<>();
    vector
        .get("accepted_j")
        .forEachEntry((home, joules) -> deliveries.add(delivery(home, joules.asLong())));
    assertEquals(3, deliveries.size());
    assertEquals(vector.get("sha256").asString(), Manifest.hash(deliveries));
  }

  /** printf 'home-10:1\nhome-1:1\n' | shasum -a 256 */
  @Test
  void linesAreSortedNotIds() {
    assertEquals(
        "be888695a6329c22b58d2ce82fd8db67fc5a031c10304ccde63cbbe5e6aa31d6",
        Manifest.hash(List.of(delivery("home-1", 1), delivery("home-10", 1))));
  }

  @Test
  void anIdThatCouldForgeALineIsRefused() {
    assertThrows(IllegalArgumentException.class, () -> delivery("home-1:5\nhome-2", 1));
    assertThrows(IllegalArgumentException.class, () -> delivery("home\u0000", 1));
  }

  private static Delivery delivery(String home, long joules) {
    return new Delivery("m", "event", "award", home, joules, joules, joules, Verdict.DELIVERED);
  }
}
