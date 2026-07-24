import { fetchSessions, fetchSessionMessages, deleteSession, transcribeAudio, sendChatRequest } from './api';

// Mock global fetch
global.fetch = jest.fn();

describe('API functions', () => {
  beforeEach(() => {
    (global.fetch as jest.Mock).mockClear();
  });

  describe('fetchSessions', () => {
    it('should fetch sessions and return data on success', async () => {
      const mockData = [{ id: '1', title: 'Test Chat' }];
      (global.fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
        json: async () => mockData,
      });

      const headers = { Authorization: 'Bearer token' };
      const result = await fetchSessions(headers);

      expect(global.fetch).toHaveBeenCalledWith('http://localhost:8000/sessions', { headers });
      expect(result).toEqual(mockData);
    });
  });

  describe('fetchSessionMessages', () => {
    it('should fetch messages for a session', async () => {
      const mockData = [{ id: 1, role: 'user', content: 'hi' }];
      (global.fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
        json: async () => mockData,
      });

      const result = await fetchSessionMessages('123', {});
      expect(global.fetch).toHaveBeenCalledWith('http://localhost:8000/sessions/123/messages', expect.anything());
      expect(result).toEqual(mockData);
    });
  });

  describe('deleteSession', () => {
    it('should delete a session', async () => {
      (global.fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
      });

      await deleteSession('123', {});
      expect(global.fetch).toHaveBeenCalledWith('http://localhost:8000/sessions/123', expect.objectContaining({ method: 'DELETE' }));
    });
  });

  describe('transcribeAudio', () => {
    it('should transcribe audio and return text', async () => {
      const mockResponse = { text: 'transcribed text' };
      (global.fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      });

      const formData = new FormData();
      formData.append('audio', 'blob');
      const headers = { 'X-Guest-Name': 'Guest' };

      const result = await transcribeAudio(formData, headers);

      expect(global.fetch).toHaveBeenCalledWith('http://localhost:8000/transcribe', {
        method: 'POST',
        headers,
        body: formData,
      });
      expect(result).toEqual(mockResponse);
    });
  });

  describe('sendChatRequest', () => {
    it('should send chat request and return response', async () => {
      const mockResponse = { body: 'stream' };
      (global.fetch as jest.Mock).mockResolvedValueOnce(mockResponse);

      const formData = new FormData();
      const headers = {};
      const controller = new AbortController();

      const result = await sendChatRequest(formData, headers, controller.signal);

      expect(global.fetch).toHaveBeenCalledWith('http://localhost:8000/chat', {
        method: 'POST',
        headers,
        body: formData,
        signal: controller.signal,
      });
      expect(result).toEqual(mockResponse);
    });
  });
});