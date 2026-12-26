import AppKit
import BloodNativeKit
import SwiftUI
import WebKit
import ImageIO

private struct VerificationError: LocalizedError {
    let detail: String
    var errorDescription: String? { detail }
}

@main
@MainActor
final class Desktop: NSObject, NSWindowDelegate {
    private let window: NSWindow
    private let tab: BrowserTab

    init(url: URL) throws {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 600),
                          styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        tab = try BrowserTab(url: url)
        super.init()
        window.title = "Blood Native Kit"
        window.delegate = self
        try tab.attach(to: window.contentView!)
    }

    func windowWillClose(_ notification: Notification) {
        NSApp.stop(nil)
    }

    static func main() throws {
        let app = NSApplication.shared
        let check = CommandLine.arguments.dropFirst().first == "--check"
        let address = check ? "about:blank" : CommandLine.arguments.dropFirst().first ?? "https://example.org/"
        guard let url = URL(string: address) else { throw URLError(.badURL) }
        let desktop = try Desktop(url: url)
        if check {
            do { try desktop.verify() }
            catch {
                let text = "Desktop verification failed: \(error.localizedDescription)\n"
                FileHandle.standardError.write(Data(text.utf8))
                try? desktop.tab.close()
                exit(EXIT_FAILURE)
            }
        } else {
            app.setActivationPolicy(.regular)
            desktop.window.center()
            desktop.window.makeKeyAndOrderFront(nil)
            app.activate()
            app.run()
        }
        try desktop.tab.close()
    }

    private func require(_ condition: @autoclosure () -> Bool, _ detail: @autoclosure () -> String) throws {
        if !condition() { throw VerificationError(detail: detail()) }
    }

    private func matchesColor(_ c: [UInt8], channel: Int) -> Bool {
        // CGContext produces premultiplied RGBA8; the original assertion uses
        // straight color channels plus a separate alpha threshold.
        guard c.count == 4, (0..<3).contains(channel), Double(c[3]) / 255 > 0.9 else { return false }
        let v = c.prefix(3).map { Double($0) / Double(c[3]) }
        return v[channel] > 0.82 && (0..<3).allSatisfy { $0 == channel || v[$0] < 0.18 }
    }

    /// The check never orders its window onto the user's desktop.
    private func verifyPixels(_ current: BrowserTab, redOnLeft: Bool, stage: String, replacementMarker: Bool = false) throws {
        guard let view = current.view else { throw VerificationError(detail: "\(stage): no live WKWebView") }
        let width = Int(view.bounds.width.rounded()), height = Int(view.bounds.height.rounded())
        try require(width > 100 && height > 100, "\(stage): hosted viewport \(width)x\(height) is empty/collapsed")
        let left = redOnLeft ? "red" : "blue", right = redOnLeft ? "blue" : "red"
        // The replacement has an extra green sentinel so a replayed initial
        // red/blue frame cannot satisfy the third live-view check.
        let marker = replacementMarker ? "<div style=\"position:fixed;inset:43.75%;background:#00ff00\"></div>" : ""
        let expression = """
          (() => {
            document.body.style.cssText = 'margin:0;background:\(left)';
            document.body.innerHTML = '<div style="position:fixed;inset:0 0 0 50%;background:\(right)"></div>\(marker)';
            return [innerWidth,innerHeight];
          })()
          """
        var result = try current.call("preview_evaluate", ["expression": expression])
        let resizeDeadline = ProcessInfo.processInfo.systemUptime + 4
        while true {
            guard let size = result["value"] as? [Int], size.count == 2 else {
                throw VerificationError(detail: "\(stage): no DOM viewport; got \(result)")
            }
            if abs(size[0] - width) <= 1 && abs(size[1] - height) <= 1 { break }
            try require(ProcessInfo.processInfo.systemUptime < resizeDeadline, "\(stage): native viewport \(width)x\(height), DOM viewport \(size)")
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.025))
            result = try current.call("preview_evaluate", ["expression": "[innerWidth,innerHeight]"])
        }
        let deadline = ProcessInfo.processInfo.systemUptime + 4
        var observed = "No decoded pixels"
        repeat {
            let png = try current.capturePNG()
            guard let source = CGImageSourceCreateWithData(png as CFData, nil),
                  let bitmap = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
                throw VerificationError(detail: "\(stage): invalid PNG")
            }
            let w = bitmap.width, h = bitmap.height
            try require(w >= width - 1 && h >= height - 1 &&
                         abs(w * height - h * width) <= 2 * max(w,h), "\(stage): capture \(w)x\(h) does not match native viewport \(width)x\(height)")
            // On Intel Sonoma, NSBitmapImageRep.colorAt can report a PNG's
            // sRGB samples in Generic/Calibrated RGB; converting that NSColor
            // again can incorrectly add green to a pure-blue pixel. Decode
            // the image with ImageIO and normalize its actual profile once.
            func rgba(_ x: Int) -> [UInt8]? {
                guard let sample = bitmap.cropping(to: CGRect(x:x, y:h/2, width:1, height:1)),
                      let space = CGColorSpace(name: CGColorSpace.sRGB) else { return nil }
                var px = [UInt8](repeating: 0, count: 4)
                let ok = px.withUnsafeMutableBytes { bytes -> Bool in
                    guard let ctx = CGContext(data: bytes.baseAddress, width: 1, height: 1,
                                              bitsPerComponent: 8, bytesPerRow: 4, space: space,
                                              bitmapInfo: CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
                    ctx.setBlendMode(.copy)
                    ctx.draw(sample, in: CGRect(x:0,y:0,width:1,height:1))
                    return true
                }
                return ok ? px : nil
            }
            func matches(_ x: Int, channel: Int) -> Bool {
                guard let c = rgba(x) else { return false }
                return matchesColor(c, channel: channel)
            }
            if matches(w / 4, channel: redOnLeft ? 0 : 2) &&
                matches(3 * w / 4, channel: redOnLeft ? 2 : 0) &&
                (!replacementMarker || matches(w / 2, channel: 1)) { return }
            observed = "\(w)x\(h); left=\(String(describing: rgba(w / 4))); center=\(String(describing: rgba(w / 2))); right=\(String(describing: rgba(3 * w / 4)))"
            // WebKit may acknowledge JS before the next composited frame for a hidden window.
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.05))
        } while ProcessInfo.processInfo.systemUptime < deadline
        throw VerificationError(detail: "\(stage): mounted view returned blank or stale pixels; \(observed)")
    }

    private func verifyMount(_ tab: BrowserTab, in host: NSHostingView<BrowserView>, stage: String) throws -> WKWebView {
        guard let view = tab.view else { throw VerificationError(detail: "\(stage): expected a live view") }
        let deadline = ProcessInfo.processInfo.systemUptime + 4
        repeat {
            host.layoutSubtreeIfNeeded()
            if view.isDescendant(of: host) && view.bounds.width > 100 && view.bounds.height > 100 { return view }
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.025))
        } while ProcessInfo.processInfo.systemUptime < deadline
        throw VerificationError(detail: "\(stage): SwiftUI did not mount a sized, live view; host \(host.bounds), view \(view.bounds), mounted=\(view.isDescendant(of: host))")
    }

    private func verify() throws {
        // Byte-oracle controls: a slightly transparent pure blue is still blue,
        // while low alpha, excess green, and too little blue must be rejected.
        try require(matchesColor([0, 0, 230, 230], channel: 2) &&
                    matchesColor([0, 42, 193, 235], channel: 2) &&
                    !matchesColor([0, 0, 229, 229], channel: 2) &&
                    !matchesColor([0, 43, 235, 235], channel: 2) &&
                    !matchesColor([0, 0, 192, 235], channel: 2) &&
                    !matchesColor([0, 0, 0, 0], channel: 2), "RGBA oracle failed opacity or channel controls")
        let tools = try NativeKit.tools()
        try require(tools.contains { $0["name"] as? String == "film_frames" }, "Public SDK catalog missing film_frames")
        try require(tab.view?.superview === window.contentView, "Initial AppKit attach failed")
        // Category-only Objective-C methods can silently disappear from a static link.
        // Exercise one unique selector from each of BNKTab(Files) and BNKTab(Network).
        let files = NSSelectorFromString("webView:runOpenPanelWithParameters:initiatedByFrame:completionHandler:")
        let network = NSSelectorFromString("webView:decidePolicyForNavigationAction:decisionHandler:")
        try require(tab.view?.uiDelegate?.responds(to: files) == true, "Files delegate category missing")
        try require(tab.view?.navigationDelegate?.responds(to: network) == true, "Network delegate category missing")
        let result = try tab.call("preview_evaluate", ["expression": "(window.bnkMountWitness = 6 * 7)"])
        try require(result["value"] as? Int == 42, "Initial DOM witness missing")
        try verifyPixels(tab, redOnLeft: true, stage: "initial AppKit")
        let host = NSHostingView(rootView: BrowserView(tab: tab))
        window.contentView = host
        let view = try verifyMount(tab, in: host, stage: "SwiftUI reparent")
        let witness = try tab.call("preview_evaluate", ["expression": "window.bnkMountWitness"])
        try require(witness["value"] as? Int == 42, "Reparenting recreated the document")
        try verifyPixels(tab, redOnLeft: false, stage: "SwiftUI reparent")
        // Switch the representable's tab and require the LIVE view to be replaced,
        // not just a retained WKWebView pointer or the previous tab's screenshot.
        let next = try BrowserTab(url: URL(string: "about:blank")!)
        host.rootView = BrowserView(tab: next)
        let replacement = try verifyMount(next, in: host, stage: "SwiftUI replacement")
        try require(view.superview == nil && replacement !== view, "SwiftUI retained its old view")
        try verifyPixels(next, redOnLeft: true, stage: "SwiftUI replacement", replacementMarker: true)
        try next.close()
        try require(replacement.superview == nil && next.view == nil, "Replacement retained after close")
        try tab.close()
        try require(tab.view == nil && view.superview == nil, "Initial view retained after close")
        do {
            _ = try tab.capturePNG()
            throw VerificationError(detail: "Closed tab accepted a capture")
        } catch is NativeKitError {}
        print("Desktop embedding passed")
    }
}
