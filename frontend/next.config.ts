import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  turbopack: {
    root: ".",
  },
  devIndicators: {
    // buildActivityPosition: 'bottom-right',
  },
};

export default nextConfig;
