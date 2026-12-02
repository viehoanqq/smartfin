import axiosClient from './axiosClient';

export const nlpAPI = {
  parseText: (text) => axiosClient.post('/nlp/parse', { text }),
  getOptions: () => axiosClient.get('/nlp/options'),
  saveFeedback: (data) => axiosClient.post('/nlp/feedback', data),
  saveDrafts: async (transactions) => {
    const response = await axiosClient.post('/transactions/bulk', { transactions });
    if (transactions.some((item) => item.type === 'saving' || item.type === 'expense')) {
      window.dispatchEvent(new Event('notifications-changed'));
    }
    return response;
  },
};
