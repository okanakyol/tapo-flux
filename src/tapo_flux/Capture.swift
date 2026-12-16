import Foundation
import ScreenCaptureKit
import CoreGraphics

import Accelerate

// A rolling Hann window covers 42.7 ms at 48 kHz.
final class Spectrum {
    let n = 2048
    let plan = vDSP_DFT_zop_CreateSetup(nil, 2048, .FORWARD)!
    var samples = [Float](repeating: 0, count: 2048)
    let window = (0..<2048).map { Float(0.5 - 0.5*cos(2 * Double.pi * Double($0)/2048)) }
    var fresh = false
    deinit { vDSP_DFT_DestroySetup(plan) }

    func push(_ data: [Float]) {
        let tail = data.suffix(n)
        samples.removeFirst(tail.count)
        samples.append(contentsOf: tail)
        fresh = true
    }

    func bands() -> [Double] {
        if !fresh { push(Array(repeating: 0, count: 1200)) }
        fresh = false
        let input = zip(samples, window).map(*)
        let zero = [Float](repeating: 0, count: n)
        var real = zero, imag = zero
        vDSP_DFT_Execute(plan, input, zero, &real, &imag)
        // Bin width 23.44 Hz. Bass, midrange and treble.
        return [1..<11, 11..<86, 86..<683].map { range in
            var energy = 0.0
            for i in range { energy += Double(real[i]*real[i] + imag[i]*imag[i]) }
            return sqrt(energy * 16 / 3) / Double(n)
        }
    }
}

func ambient(_ base: UnsafeMutableRawPointer, _ w: Int, _ h: Int, _ stride: Int) -> [Double] {
    var rows = [Int](repeating: 0, count: h)
    var cols = [Int](repeating: 0, count: w)
    for y in 0..<h {
        let row = base.advanced(by: y*stride).assumingMemoryBound(to: UInt8.self)
        for x in 0..<w {
            let i = 4*x
            if max(row[i],row[i+1],row[i+2]) > 13 {
                rows[y] += 1
                cols[x] += 1
            }
        }
    }
    // Crop only paired dark margins. A dark object on one side stays in frame.
    func margin(_ counts: [Int], _ length: Int) -> Int {
        var m = 0
        while m < counts.count/4 && max(counts[m], counts[counts.count-1-m]) <= length/30 { m += 1 }
        return m
    }
    let dx = margin(cols,h), dy = margin(rows,w)
    var r = 0.0, g = 0.0, b = 0.0, total = 0.0, light = 0.0, area = 0.0
    for y in dy..<(h-dy) {
        let row = base.advanced(by: y*stride).assumingMemoryBound(to: UInt8.self)
        for x in dx..<(w-dx) {
            let i = 4*x
            let red = Double(row[i+2]), green = Double(row[i+1]), blue = Double(row[i])
            let hi = max(red,green,blue), chroma = hi - min(red,green,blue)
            let edge = x-dx < (w-2*dx)/6 || w-dx-x <= (w-2*dx)/6 ||
                       y-dy < (h-2*dy)/6 || h-dy-y <= (h-2*dy)/6
            var weight = edge ? 1.0 : 0.14
            // Suppress white subtitles and player controls near the lower center.
            if y > dy + (h-2*dy)*2/3 && x > w/5 && x < w*4/5 && hi > 185 && chroma < 32 {
                weight *= 0.08
            }
            light += weight*(0.213*red + 0.715*green + 0.072*blue)
            area += weight
            weight *= (0.12 + chroma/190) * min(1, hi/45)
            r += red*weight
            g += green*weight
            b += blue*weight
            total += weight
        }
    }
    let d = max(total, 0.001)
    return [r/d, g/d, b/d, light/area]
}

// Both capture callbacks and the timer run on the same serial queue.
final class Meter: NSObject, SCStreamOutput, SCStreamDelegate {
    var color: [Double]?
    let spectrum = Spectrum()

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        fail(error.localizedDescription)
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer,
                of type: SCStreamOutputType) {
        if type == .audio {
            guard let block = sample.dataBuffer,
                  let format = sample.formatDescription?.audioStreamBasicDescription,
                  format.mBitsPerChannel == 32,
                  format.mFormatFlags & kAudioFormatFlagIsFloat != 0 else { return }
            let n = CMBlockBufferGetDataLength(block)
            guard n > 0, n % 4 == 0 else { return }
            var data = [Float](repeating: 0, count: n / 4)
            let result = data.withUnsafeMutableBytes {
                CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: n, destination: $0.baseAddress!)
            }
            if result == 0 {
                let channels = Int(format.mChannelsPerFrame)
                if channels == 2 {
                    let planar = format.mFormatFlags & kAudioFormatFlagIsNonInterleaved != 0
                    let count = data.count/2
                    spectrum.push((0..<count).map { i in
                        let left = planar ? i : 2*i
                        let right = planar ? i+count : 2*i+1
                        return (data[left]+data[right])*0.5
                    })
                } else { spectrum.push(data) }
            }
            return
        }
        guard type == .screen, let frame = sample.imageBuffer,
              CVPixelBufferLockBaseAddress(frame, .readOnly) == kCVReturnSuccess else { return }
        defer { CVPixelBufferUnlockBaseAddress(frame, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(frame) else { return }
        let w = CVPixelBufferGetWidth(frame), h = CVPixelBufferGetHeight(frame)
        color = ambient(base, w, h, CVPixelBufferGetBytesPerRow(frame))
    }

    func emit(_ music: Bool) {
        if let c = color {
            let bands = music ? spectrum.bands() : [0,0,0]
            print(c[0], c[1], c[2], c[3], bands[0], bands[1], bands[2])
            fflush(stdout)
        }
    }
}

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

#if !TEST_METER
@main struct Capture {
    static func main() async {
        do {
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
            guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() })
                else { fail("Main display unavailable") }
            let config = SCStreamConfiguration()
            config.width = 96
            config.height = max(16, 96 * display.height / display.width)
            config.pixelFormat = kCVPixelFormatType_32BGRA
            config.minimumFrameInterval = CMTime(value: 1, timescale: 20)
            config.capturesAudio = !CommandLine.arguments.contains("--silent")
            config.sampleRate = 48000
            config.channelCount = 2
            let meter = Meter(), queue = DispatchQueue(label: "meter")
            let filter = SCContentFilter(display: display, excludingWindows: [])
            let stream = SCStream(filter: filter, configuration: config, delegate: meter)
            try stream.addStreamOutput(meter, type: .screen, sampleHandlerQueue: queue)
            if config.capturesAudio {
                try stream.addStreamOutput(meter, type: .audio, sampleHandlerQueue: queue)
            }
            try await stream.startCapture()
            let timer = DispatchSource.makeTimerSource(queue: queue)
            let music = config.capturesAudio
            timer.schedule(deadline: .now(), repeating: .milliseconds(music ? 25 : 50))
            timer.setEventHandler { meter.emit(music) }
            timer.resume()
            while true {
                try await Task.sleep(nanoseconds: 1_000_000_000)
                withExtendedLifetime((stream,timer)) {}
            }
        } catch { fail(error.localizedDescription) }
    }
}
#endif
