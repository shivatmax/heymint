// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Taps on the frame of the screen, felt by the motion sensor: where it was tapped is told by how the Mac moves. Nobody's Mac, desk or
// finger moves the same way, so it is taught (Teach.swift). Only numbers go in and out, so it can be checked without a sensor (Tests/).
//
// The idea of the display's edges as buttons is LidTap's, by Yemcube. This is written from scratch, with nothing of its code.

import Foundation

typealias Move = SIMD3<Double>

/// One reading of the sensor, in seconds. Turning in degrees a second, or pushing in g.
struct Reading { var at: Double; var turn: Bool; var v: Move }

/// Readings -> knocks: short, sharp moves of the Mac.
struct Knocks {
    struct Knock: Equatable {
        var at: Double
        var strength: Double            // how much it turned the Mac, at most
        var shape: [Double]             // what it looked like, whatever its strength
    }
    // At rest this sensor stays below 0.35 degrees a second and 0.002 g (measured on an M5 MacBook Pro)
    static let least = 1.3, leastPush = 0.008
    static let before = 0.004, after = 0.076, bins = 16, pause = 0.09

    private struct Track {
        var at: [Double] = [], v: [Move] = []
        var low = Move.zero, begun = false
        mutating func add(_ time: Double, _ value: Move) {
            if !begun { (low, begun) = (value, true) }
            low += (value - low) * 0.11                      // slower than about 15 a second: moving the Mac, not a knock
            at.append(time)
            v.append(value - low)
            if at.count > 1200 { at.removeFirst(600); v.removeFirst(600) }
        }
        mutating func clear() { self = Track() }
    }
    private var turns = Track(), pushes = Track()
    private var floor = 0.25, floorPush = 0.0015             // what is normal now: music, a train, a lap
    private var begun: Double?, quiet = -10.0
    private var last = (at: -10.0, strength: 0.0)
    /// How hard a tap has to be: 1 is normal, less is lighter.
    var hard = 1.0

    mutating func clear() { let hard = hard; self = Knocks(); self.hard = hard }

    /// -> a knock, once it is over
    mutating func feel(_ reading: Reading) -> Knock? {
        let size: Double
        if reading.turn {
            turns.add(reading.at, reading.v)
            size = Self.length(turns.v[turns.v.count - 1])
        } else {
            pushes.add(reading.at, reading.v)
            size = Self.length(pushes.v[pushes.v.count - 1])
        }
        if let begun {
            guard reading.turn, reading.at >= begun + Self.after + 0.006 else { return nil }
            self.begun = nil
            quiet = begun + Self.pause
            return make(begun)
        }
        // right after a knock the lid still swings: only something about as strong is another one
        let echo = reading.at - last.at < 0.7 ? last.strength * 0.3 : 0
        if reading.turn {
            let over = size > max(Self.least * hard, 5 * floor, echo)
            if over, reading.at > quiet, turns.at.count > 40 { begun = reading.at }
            else { floor += (min(size, 4 * floor) - floor) * 0.002 }
        } else { floorPush += (min(size, 4 * floorPush) - floorPush) * 0.002 }
        return nil
    }

    private static func length(_ v: Move) -> Double { (v * v).sum().squareRoot() }

    private mutating func make(_ trigger: Double) -> Knock? {
        // its start: the first reading that has a quarter of the largest
        let near = turns.at.indices.filter { turns.at[$0] >= trigger - 0.02 && turns.at[$0] <= trigger + 0.03 }
        let top = near.map { Self.length(turns.v[$0]) }.max() ?? 0
        guard let start = near.first(where: { Self.length(turns.v[$0]) >= top / 4 }) else { return nil }
        var from = turns.at[start]                           // and between two readings, where it crossed that line
        if start > 0 {
            let one = Self.length(turns.v[start - 1]), two = Self.length(turns.v[start])
            if two > one, one < top / 4 { from -= (turns.at[start] - turns.at[start - 1]) * (two - top / 4) / (two - one) }
        }
        let turn = Self.cut(turns, from), push = Self.cut(pushes, from)
        let whole = near.map { Self.length(turns.v[$0]) }.max() ?? 0
        let felt = pushes.at.indices.filter { pushes.at[$0] >= from - Self.before && pushes.at[$0] <= from + 0.04 }.map { Self.length(pushes.v[$0]) }.max() ?? 0
        guard felt > max(Self.leastPush * hard, 4 * floorPush) else { return nil }          // turned without a push: carried, not tapped
        last = (from, whole)
        return Knock(at: from, strength: whole, shape: Self.unit(turn) + Self.unit(push).map { $0 * 0.8 })
    }

    /// The means of 5 ms each, axis by axis.
    private static func cut(_ track: Track, _ from: Double) -> [Double] {
        var sums = [Move](repeating: .zero, count: bins), many = [Double](repeating: 0, count: bins)
        let step = (before + after) / Double(bins)
        for (n, at) in track.at.enumerated() where at >= from - before && at < from + after {
            let spot = (at - from + before) / step - 0.5, low = Int(spot.rounded(.down)), part = spot - Double(low)     // (shared by the two it lies between)
            for (bin, share) in [(low, 1 - part), (low + 1, part)] where bin >= 0 && bin < bins {
                sums[bin] += track.v[n] * share
                many[bin] += share
            }
        }
        var out: [Double] = []
        for axis in 0..<3 { for bin in 0..<bins { out.append(many[bin] > 0 ? sums[bin][axis] / many[bin] : 0) } }
        return out
    }
    private static func unit(_ v: [Double]) -> [Double] {
        let size = v.reduce(0) { $0 + $1 * $1 }.squareRoot()
        return size > 1e-9 ? v.map { $0 / size } : v
    }
}

/// Where a knock was, from the ones it was taught. Everyday bumps are a kind of their own.
struct Ear {
    struct Sample: Codable, Equatable { var place: Place?; var shape: [Double]; var strength: Double }
    struct Guess: Equatable { var place: Place; var far: Double }

    let samples: [Sample]
    private var seen: [(place: Place?, z: [Double])] = []
    private var turn: [[Double]] = []           // makes the ways that differ by chance small, and the ones that tell places apart large
    private(set) var limit = 0.0
    private(set) var least = 0.0                // softer than any it was taught: not one of theirs

    static let enough = 6                       // taps for each place

    /// nil: not taught enough.
    init?(_ samples: [Sample]) {
        let size = samples.first?.shape.count ?? 0
        guard size > 0, samples.allSatisfy({ $0.shape.count == size && $0.shape.allSatisfy(\.isFinite) }) else { return nil }
        guard Place.frame.allSatisfy({ place in samples.filter { $0.place == place }.count >= Self.enough }) else { return nil }
        self.samples = samples
        turn = Self.whiten(samples)
        seen = samples.map { ($0.place, Self.times(turn, $0.shape)) }
        // how far a good tap is from its own kind, each looked at as if it were new
        let own = seen.indices.filter { seen[$0].place != nil }.map { far(seen[$0].z, seen[$0].place, but: $0) }.sorted()
        limit = own[min(own.count - 1, Int(0.9 * Double(own.count)))] * 1.35
        let strengths = samples.filter { $0.place != nil }.map(\.strength).sorted()
        least = strengths[strengths.count / 10] * 0.45
    }

    /// How far it is from the two nearest of that kind.
    private func far(_ z: [Double], _ place: Place?, but skip: Int? = nil) -> Double {
        var best = [Double.infinity, Double.infinity]
        for (n, one) in seen.enumerated() where one.place == place && n != skip {
            var sum = 0.0
            for k in z.indices { let d = z[k] - one.z[k]; sum += d * d }
            let d = sum.squareRoot()
            if d < best[0] { best = [d, best[0]] } else if d < best[1] { best[1] = d }
        }
        return best[1].isFinite ? (best[0] + best[1]) / 2 : best[0]
    }

    /// Every place with how far the knock is from it, the nearest first; nothing when it was a bump, or like nothing it knows.
    private func guesses(_ knock: Knocks.Knock, but skip: Int? = nil) -> (all: [Guess], bump: Double) {
        let z = Self.times(turn, knock.shape)
        return (Place.frame.map { Guess(place: $0, far: far(z, $0, but: skip)) }.sorted { $0.far < $1.far }, far(z, nil, but: skip))
    }

    func place(_ knock: Knocks.Knock, but skip: Int? = nil) -> Place? {
        guard knock.strength >= least else { return nil }
        let (all, bump) = guesses(knock, but: skip)
        return all[0].far <= limit && all[0].far * 1.12 <= all[1].far && all[0].far < bump ? all[0].place : nil
    }

    /// Two taps say more than one: together they may be a little less clear each.
    func place(_ one: Knocks.Knock, _ two: Knocks.Knock) -> Place? {
        guard max(one.strength, two.strength) >= least, min(one.strength, two.strength) >= least * 0.6 else { return nil }
        let a = guesses(one), b = guesses(two)
        var sums: [Guess] = []
        for guess in a.all { sums.append(Guess(place: guess.place, far: (guess.far + b.all.first { $0.place == guess.place }!.far) / 2)) }
        sums.sort { $0.far < $1.far }
        let each = max(a.all.first { $0.place == sums[0].place }!.far, b.all.first { $0.place == sums[0].place }!.far)
        guard sums[0].far <= limit, each <= limit * 1.3, sums[0].far * 1.08 <= sums[1].far, sums[0].far < (a.bump + b.bump) / 2 else { return nil }
        return sums[0].place
    }

    /// What it was taught, each looked at as if it were new. -> right, of how many
    func score() -> [Place: (right: Int, of: Int)] {
        var out: [Place: (right: Int, of: Int)] = [:]
        for place in Place.frame { out[place] = (0, 0) }
        // (all of it is worked out again without the one that is asked about: with it, it would only show that it remembers)
        for (n, sample) in samples.enumerated() {
            guard let place = sample.place else { continue }
            var kept = samples
            kept.remove(at: n)
            let got = Ear(without: kept, limit, least).place(Knocks.Knock(at: 0, strength: sample.strength, shape: sample.shape))
            out[place]! = (out[place]!.right + (got == place ? 1 : 0), out[place]!.of + 1)
        }
        return out
    }
    private init(without samples: [Sample], _ limit: Double, _ least: Double) {
        (self.samples, self.limit, self.least) = (samples, limit, least)
        turn = Self.whiten(samples)
        seen = samples.map { ($0.place, Self.times(turn, $0.shape)) }
    }

    // --- numbers

    private static func times(_ m: [[Double]], _ v: [Double]) -> [Double] {
        var out = [Double](repeating: 0, count: m.count)
        for (r, row) in m.enumerated() {
            var sum = 0.0
            for c in 0...min(r, v.count - 1) { sum += row[c] * v[c] }       // (what is above the diagonal is 0)
            out[r] = sum
        }
        return out
    }

    /// How taps in one place differ from each other (their covariance, drawn towards a plain one, as there are few of them) -> the matrix
    /// that evens it out: the inverse of its Cholesky factor.
    private static func whiten(_ samples: [Sample]) -> [[Double]] {
        let size = samples[0].shape.count
        var cov = [[Double]](repeating: [Double](repeating: 0, count: size), count: size), many = 0.0
        for place in Place.frame {
            let own = samples.filter { $0.place == place }.map(\.shape)
            guard own.count > 1 else { continue }
            var mean = [Double](repeating: 0, count: size)
            for one in own { for n in 0..<size { mean[n] += one[n] / Double(own.count) } }
            for one in own {
                let d = (0..<size).map { one[$0] - mean[$0] }
                for r in 0..<size { for c in 0...r { cov[r][c] += d[r] * d[c] } }
            }
            many += Double(own.count - 1)
        }
        var trace = 0.0
        for n in 0..<size { trace += cov[n][n] / max(1, many) }
        let plain = max(trace / Double(size), 1e-6), draw = 0.35
        for r in 0..<size { for c in 0...r { cov[r][c] = (1 - draw) * cov[r][c] / max(1, many) + (r == c ? draw * plain : 0) } }
        var low = cov
        for r in 0..<size {
            for c in 0...r {
                var sum = cov[r][c]
                for k in 0..<c { sum -= low[r][k] * low[c][k] }
                low[r][c] = r == c ? max(sum, 1e-12).squareRoot() : sum / low[c][c]
            }
        }
        var out = [[Double]](repeating: [Double](repeating: 0, count: size), count: size)
        for c in 0..<size {
            for r in c..<size {
                var sum = r == c ? 1.0 : 0.0
                for k in c..<r { sum -= low[r][k] * out[k][c] }
                out[r][c] = sum / low[r][r]
            }
        }
        return out
    }
}

/// One tap or two?
struct Pairs {
    static let shortest = 0.09, longest = 0.55
    private var first: Knocks.Knock?

    /// `twice`, `once`: the places that do something then. -> what to do now: at most a tap that nothing followed, and this one
    mutating func hear(_ knock: Knocks.Knock, _ ear: Ear, once: Set<Place>, twice: Set<Place>) -> [(Place, Way)] {
        var out: [(Place, Way)] = []
        if let one = first, knock.at - one.at <= Self.longest {
            guard knock.at - one.at >= Self.shortest else { return [] }
            first = nil
            if let place = ear.place(one, knock) { return twice.contains(place) ? [(place, .twice)] : [] }
            if ear.place(one) != nil { return [] }                                  // (else it was a bump, and this begins anew)
        } else if let one = first, let place = ear.place(one), once.contains(place) { out.append((place, .once)) }          // it came too late to be its second
        first = nil
        if let place = ear.place(knock), once.contains(place), !twice.contains(place) { return out + [(place, .once)] }      // nothing to wait for
        first = knock
        return out
    }

    /// Time went by. -> a single tap that nothing followed
    mutating func wait(_ now: Double, _ ear: Ear, once: Set<Place>) -> (Place, Way)? {
        guard let one = first, now - one.at > Self.longest + 0.09 else { return nil }
        first = nil
        guard let place = ear.place(one), once.contains(place) else { return nil }
        return (place, .once)
    }
    mutating func clear() { first = nil }
}
