import { NextRequest, NextResponse } from "next/server";

export async function POST(req: NextRequest) {
  try {
    const { model, prompt } = await req.json();

    const backendUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8080";
    
    const response = await fetch(`${backendUrl}/api/v1/generate/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": "Bearer secret-key-1"
      },
      body: JSON.stringify({ model, prompt })
    });

    if (!response.ok) {
      const errorText = await response.text();
      return NextResponse.json({ error: `Backend Error: ${response.status} ${errorText}` }, { status: response.status });
    }

    // Stream the backend response directly back to the client
    return new NextResponse(response.body, {
      headers: {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive"
      }
    });
  } catch (error: any) {
    console.error("API Route Error:", error);
    return NextResponse.json({ error: error.message }, { status: 500 });
  }
}
