package io.vanja.ballast.ledger.domain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.math.BigInteger;
import java.util.Arrays;
import java.util.Random;
import org.junit.jupiter.api.Test;

class SharesTest {
  @Test
  void theLargestRemaindersGetTheRestAndTiesGoToTheFirst() {
    assertArrayEquals(new long[] {4, 3, 3}, Shares.split(10, new long[] {1, 1, 1}));
    assertArrayEquals(new long[] {1, 4, 5}, Shares.split(10, new long[] {1, 3, 4})); // 1.25 3.75 5
    assertArrayEquals(new long[] {0, 1}, Shares.split(1, new long[] {0, 5}));
    assertArrayEquals(new long[] {}, Shares.split(0, new long[] {}));
    assertThrows(IllegalArgumentException.class, () -> Shares.split(1, new long[] {0}));
  }

  @Test
  void partsAlwaysEqualTheWholeAndStayWithinOneOfTheExactShare() {
    for (long seed = 0; seed < 20_000; seed++) {
      Random random = new Random(seed);
      long[] weights =
          random.longs(1 + random.nextInt(40), 0, 1L << (1 + random.nextInt(62))).toArray();
      weights[0]++; // at least one home counts
      long whole = random.nextLong(Long.MAX_VALUE);
      long[] parts = Shares.split(whole, weights);
      BigInteger total =
          Arrays.stream(weights)
              .mapToObj(BigInteger::valueOf)
              .reduce(BigInteger.ZERO, BigInteger::add);
      assertEquals(whole, Arrays.stream(parts).sum(), "seed " + seed);
      for (int i = 0; i < parts.length; i++) {
        // |part - whole * weight / total| < 1, without dividing
        BigInteger off =
            BigInteger.valueOf(parts[i])
                .multiply(total)
                .subtract(BigInteger.valueOf(whole).multiply(BigInteger.valueOf(weights[i])));
        assertTrue(off.abs().compareTo(total) < 0, "seed " + seed);
      }
    }
  }

  @Test
  void aProductBeyond64BitsIsExactAndAResultBeyondItIsRefused() {
    BigInteger divisor = BigInteger.valueOf(Long.MAX_VALUE);
    assertEquals(Long.MAX_VALUE, Shares.floor(divisor, Long.MAX_VALUE, Long.MAX_VALUE));
    assertThrows(ArithmeticException.class, () -> Shares.floor(BigInteger.ONE, Long.MAX_VALUE, 2));
  }
}
