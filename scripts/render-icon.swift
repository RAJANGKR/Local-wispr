import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

// VoiceDock's brand mark: a bold, compact voice waveform on a mint tile.
// Render from geometry so every icon size is reproducible.
let output = CommandLine.arguments[1]
let side = 1024
let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
let context = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8,
                        bytesPerRow: 0, space: colorSpace,
                        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
func color(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> CGColor {
    CGColor(colorSpace: colorSpace, components: [r, g, b, a])!
}

let tile = CGRect(x: 96, y: 96, width: 832, height: 832)
let tilePath = CGPath(roundedRect: tile, cornerWidth: 194, cornerHeight: 194, transform: nil)
context.setAllowsAntialiasing(true)
context.setShouldAntialias(true)

// A subdued shadow, with a transparent canvas for Finder/Dock backgrounds.
context.saveGState()
context.setShadow(offset: CGSize(width: 0, height: -15), blur: 25,
                  color: color(0.02, 0.10, 0.09, 0.23))
context.setFillColor(color(0.33, 0.78, 0.65))
context.addPath(tilePath)
context.fillPath()
context.restoreGState()

context.saveGState()
context.addPath(tilePath)
context.clip()
let gradient = CGGradient(colorsSpace: colorSpace,
                          colors: [color(0.77, 0.98, 0.87), color(0.43, 0.82, 0.72)] as CFArray,
                          locations: [0, 1])!
context.drawLinearGradient(gradient, start: CGPoint(x: 110, y: 920),
                           end: CGPoint(x: 910, y: 96),
                           options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
context.restoreGState()

let inner = tile.insetBy(dx: 5, dy: 5)
context.addPath(CGPath(roundedRect: inner, cornerWidth: 189, cornerHeight: 189, transform: nil))
context.setStrokeColor(color(1, 1, 1, 0.35))
context.setLineWidth(3)
context.strokePath()

// Five pill-ended columns form a distinctive asymmetric audio wave.
let heights: [CGFloat] = [154, 300, 432, 256, 132]
let widths: CGFloat = 65
let gap: CGFloat = 33
let span = widths * CGFloat(heights.count) + gap * CGFloat(heights.count - 1)
let left = (1024 - span) / 2
context.setFillColor(color(0.065, 0.20, 0.19))
for (index, height) in heights.enumerated() {
    let x = left + CGFloat(index) * (widths + gap)
    let rect = CGRect(x: x, y: (1024 - height) / 2, width: widths, height: height)
    context.addPath(CGPath(roundedRect: rect, cornerWidth: widths / 2,
                           cornerHeight: widths / 2, transform: nil))
    context.fillPath()
}

let png = URL(fileURLWithPath: output) as CFURL
let destination = CGImageDestinationCreateWithURL(png, UTType.png.identifier as CFString, 1, nil)!
CGImageDestinationAddImage(destination, context.makeImage()!, nil)
if !CGImageDestinationFinalize(destination) {
    fatalError("Could not write the icon PNG")
}
