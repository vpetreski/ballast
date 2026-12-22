package io.vanja.ballast.ledger.domain;

import java.math.BigInteger;
import java.util.Arrays;
import java.util.Comparator;
import java.util.stream.IntStream;

/** Exact arithmetic for splitting money. No floating point, and no product is cut to 64 bits. */
final class Shares {
  private Shares() {}

  /**
   * Splits a whole in proportion to the weights so that the parts add up to it exactly. Every part
   * is rounded down, then the largest remainders get one more each; equal remainders go to the
   * earlier position. A weight of zero never gets anything.
   */
  static long[] split(long whole, long[] weights) {
    BigInteger total =
        Arrays.stream(weights)
            .mapToObj(BigInteger::valueOf)
            .reduce(BigInteger.ZERO, BigInteger::add);
    long[] parts = new long[weights.length];
    if (whole == 0) {
      return parts;
    }
    if (whole < 0 || total.signum() <= 0) {
      throw new IllegalArgumentException("cannot split " + whole + " by weights of " + total);
    }
    BigInteger[] remainders = new BigInteger[weights.length];
    long left = whole;
    for (int i = 0; i < weights.length; i++) {
      BigInteger[] quota =
          BigInteger.valueOf(whole)
              .multiply(BigInteger.valueOf(weights[i]))
              .divideAndRemainder(total);
      parts[i] = quota[0].longValueExact();
      remainders[i] = quota[1];
      left -= parts[i];
    }
    IntStream.range(0, weights.length)
        .boxed()
        .sorted(
            Comparator.comparing((Integer i) -> remainders[i])
                .reversed()) // stable: ties keep their order
        .limit(left)
        .forEach(i -> parts[i]++);
    return parts;
  }

  /**
   * The product of the factors divided by the divisor, rounded down. Throws if it does not fit 64
   * bits.
   */
  static long floor(BigInteger divisor, long... factors) {
    return Arrays.stream(factors)
        .mapToObj(BigInteger::valueOf)
        .reduce(BigInteger.ONE, BigInteger::multiply)
        .divide(divisor)
        .longValueExact();
  }
}
