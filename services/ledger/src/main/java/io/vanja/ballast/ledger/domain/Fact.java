package io.vanja.ballast.ledger.domain;

import java.util.regex.Pattern;

/**
 * Something another service told us. The last fact about an award, an event, or a home and event is
 * the one that counts, also when it says again what was said before the last but one.
 */
public sealed interface Fact permits Award, Delivery, Manifest {

  /**
   * Printable ASCII without the ':' and newline that separate the lines of a manifest hash, and
   * without anything PostgreSQL would refuse to store. A stricter alphabet than the contract asks
   * for, so a strange id is rejected once instead of failing forever.
   */
  Pattern ID = Pattern.compile("[A-Za-z0-9_.-]{1,100}");

  static void requireId(String what, String id) {
    require(ID.matcher(id).matches(), what + " is not a plain identifier");
  }

  static void require(boolean holds, String otherwise) {
    if (!holds) {
      throw new IllegalArgumentException(otherwise);
    }
  }
}
