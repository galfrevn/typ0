class Typ0 < Formula
  desc "Terminal coding agent"
  homepage "https://github.com/galfrevn/typ0"
  version "__VERSION__"
  license "Apache-2.0"

  on_macos do
    if Hardware::CPU.arm?
      url "https://github.com/galfrevn/typ0/releases/download/v__VERSION__/typ0-macos-arm64"
      sha256 "__SHA256_MACOS_ARM64__"
    end
  end

  on_linux do
    if Hardware::CPU.intel?
      url "https://github.com/galfrevn/typ0/releases/download/v__VERSION__/typ0-linux-x86_64"
      sha256 "__SHA256_LINUX_X86_64__"
    elsif Hardware::CPU.arm?
      url "https://github.com/galfrevn/typ0/releases/download/v__VERSION__/typ0-linux-arm64"
      sha256 "__SHA256_LINUX_ARM64__"
    end
  end

  def install
    bin.install Dir["typ0-*"].first => "typ0"
  end
end
