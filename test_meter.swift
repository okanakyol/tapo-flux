import Foundation

@main struct Check {
    static func main() {
        for (band, hz) in [94.0, 750, 6000].enumerated() {
            let meter = Spectrum()
            meter.push((0..<2048).map { Float(sin(2 * Double.pi * hz * Double($0)/48000)) })
            let levels = meter.bands()
            print(hz, levels)
            precondition(levels[band] > 0.69 && levels.reduce(0,+) - levels[band] < 0.03)
        }
        var pixels = [UInt8](repeating: 0, count: 96*54*4)
        func sample() -> [Double] {
            pixels.withUnsafeMutableBytes { ambient($0.baseAddress!,96,54,96*4) }
        }
        precondition(sample() == [0,0,0,0])
        for y in 8..<46 {
            for x in 0..<96 { pixels[(y*96+x)*4+2] = 200 }
        }
        precondition(abs(sample()[3]-42.6) < 0.01)
        for y in 39..<42 {
            for x in 30..<66 {
                for i in 0..<3 { pixels[(y*96+x)*4+i] = 255 }
            }
        }
        print(sample())
        precondition(sample()[1] < 2 && sample()[3] < 45)
    }
}
