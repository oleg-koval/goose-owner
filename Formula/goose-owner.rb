class GooseOwner < Formula
  desc "Git-aware check receipts and engineering workflows for Goose CLI"
  homepage "https://github.com/oleg-koval/goose-owner"
  url "https://github.com/oleg-koval/goose-owner/releases/download/v0.6.0/goose-owner-0.6.0.zip"
  sha256 "8640e8d80ca88207eda7e977f8a6f7ebbe58819ef362447ba35aa7171ba760bd"
  license "Apache-2.0"

  depends_on :macos

  def install
    libexec.install Dir["*"]
    bin.install_symlink libexec/"git-receipt"
    (bin/"goose-owner-demo").write <<~SH
      #!/bin/bash
      exec /usr/bin/python3 -B "#{libexec}/tools/demo.py" "$@"
    SH
    (bin/"goose-owner-setup").write <<~SH
      #!/bin/bash
      exec /usr/bin/python3 -B "#{libexec}/install.py" "$@"
    SH
  end

  def caveats
    <<~EOS
      Run goose-owner-demo without a provider. No profile has been installed.
      For a fresh profile only, install stock Goose CLI, review the files under
      #{opt_libexec}, then run goose-owner-setup --check and goose-owner-setup.
      Add ~/.local/bin to PATH. Homebrew never updates or removes that profile.
    EOS
  end

  test do
    assert_match "Validated 15 recipes", shell_output("#{bin}/goose-owner-setup --check")
    assert_match '"current": false', shell_output("#{bin}/goose-owner-demo")
    ENV["GIT_RECEIPT_STATE"] = (testpath/"state").to_s
    (testpath/"project").mkpath
    cd "project" do
      system "git", "init", "-q", "-b", "main"
      (testpath/"project/input").write "ready"
      system "git", "add", "input"
      system "git", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "commit", "--allow-empty", "-qm", "base"
      system bin/"git-receipt", "run", "unit", "--", "/usr/bin/true"
      assert_equal "PASS", shell_output("#{bin}/git-receipt show unit").strip
      system bin/"git-receipt", "run", "focused", "--scope", "input", "--", "/usr/bin/true"
      system bin/"git-receipt", "compare", "--base", "main"
      sha = shell_output("git rev-parse HEAD").strip
      gate = "#{bin}/git-receipt gate unit --commit #{sha} -- /usr/bin/true"
      assert_equal "PASS", shell_output(gate).strip
      (testpath/"project/edit").write "draft"
      assert_match "WARNING", shell_output("#{bin}/git-receipt warn unit")
      assert_match "fingerprint_changed", shell_output(gate, 1)
      assert_match "fingerprint_changed", shell_output("#{bin}/git-receipt show unit --explain", 1)
      assert_match "PASS (scoped: 1)", shell_output("#{bin}/git-receipt show focused")
      assert_match '"path": "edit"', shell_output("#{bin}/git-receipt show unit --files", 1)
      assert_match '"scope": "outside"', shell_output("#{bin}/git-receipt show focused --files")
      system bin/"git-receipt", "recheck", "unit", "--", "/usr/bin/true"
      assert_equal "PASS", shell_output("#{bin}/git-receipt show unit").strip
    end
    refute_predicate testpath/".local/share/goose-owner", :exist?
  end
end
